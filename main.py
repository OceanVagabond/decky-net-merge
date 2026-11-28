import asyncio
from contextlib import suppress
from datetime import datetime, timezone
import json
import os
import signal
import socket
import time
from typing import Any

import decky

NET_MERGE_BIN = os.path.join(decky.DECKY_PLUGIN_DIR, "bin", "net-merge")
SETTINGS_DIR = decky.DECKY_PLUGIN_SETTINGS_DIR
RUNTIME_DIR = decky.DECKY_PLUGIN_RUNTIME_DIR
LOG_DIR = decky.DECKY_PLUGIN_LOG_DIR

PLUGIN_SETTINGS_PATH = os.path.join(SETTINGS_DIR, "settings.json")
ENGINE_SETTINGS_PATH = os.path.join(RUNTIME_DIR, "settings.json")
ENGINE_STATUS_PATH = os.path.join(RUNTIME_DIR, "status.json")
ENGINE_LOG_PATH = os.path.join(LOG_DIR, "net-merge.log")
ENGINE_PID_PATH = os.path.join(RUNTIME_DIR, "engine.pid")
ENGINE_OFF_PATH = os.path.join(RUNTIME_DIR, "ctl", "off")
INSTANCE_SOCKET = b"\0net-merge"

VALID_IPV6_MODES = ("auto", "off", "on")

# Decky SIGKILLs a plugin that is still alive 5s after _unload() starts.
UNLOAD_DEADLINE_SEC = 3.5

DEFAULT_SETTINGS: dict[str, Any] = {
    "version": 1,
    "game_mode": False,
    "phone_cooling": False,
    "ipv6": "auto",
    "auto_start": False,
}


def _unlink(*paths: str) -> None:
    for path in paths:
        with suppress(OSError):
            os.remove(path)


class Plugin:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._proc: asyncio.subprocess.Process | None = None
        self._watch_task: asyncio.Task[None] | None = None
        self._autostart_task: asyncio.Task[None] | None = None
        self._stopping: bool = False
        self._unloading: bool = False
        self._last_error: str | None = None

    @staticmethod
    def _has_ipv4_default_route() -> bool:
        with suppress(OSError, ValueError):
            with open("/proc/net/route", "r", encoding="utf-8") as f:
                for line in f.readlines()[1:]:
                    parts = line.split()
                    if len(parts) >= 8 and parts[0] not in ("lo", "net-merge"):
                        if parts[1] == "00000000" and parts[7] == "00000000" and (int(parts[3], 16) & 0x1):
                            return True
        return False

    def _cancel_autostart(self) -> None:
        task, self._autostart_task = self._autostart_task, None
        if task is not None and not task.done():
            task.cancel()

    @staticmethod
    def _clean_env() -> dict[str, str]:
        env = os.environ.copy()
        # Strip Steam / Gamescope / PyInstaller variables that can break child binaries.
        for var in ("LD_LIBRARY_PATH", "LD_PRELOAD", "PYTHONPATH", "PYTHONHOME"):
            env.pop(var, None)
        env["PATH"] = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
        return env

    @staticmethod
    def _atomic_write_json(target_path: str, payload: dict[str, Any]) -> None:
        os.makedirs(os.path.dirname(target_path), exist_ok=True)
        tmp_path = target_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
            f.write("\n")
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, target_path)

    def _load_settings(self) -> dict[str, Any]:
        cfg = DEFAULT_SETTINGS.copy()
        with suppress(OSError, json.JSONDecodeError):
            with open(PLUGIN_SETTINGS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                ipv6 = data.get("ipv6", "auto")
                cfg.update(
                    game_mode=bool(data.get("game_mode", False)),
                    phone_cooling=bool(data.get("phone_cooling", False)),
                    ipv6=ipv6 if ipv6 in VALID_IPV6_MODES else "auto",
                    auto_start=bool(data.get("auto_start", False)),
                )
        return cfg

    def _save_settings(self, cfg: dict[str, Any]) -> None:
        self._atomic_write_json(PLUGIN_SETTINGS_PATH, {**DEFAULT_SETTINGS, **cfg, "version": 1})

    def _sync_engine_settings(self, cfg: dict[str, Any]) -> None:
        self._atomic_write_json(
            ENGINE_SETTINGS_PATH,
            {
                "version": 1,
                "phone_cooling": bool(cfg["phone_cooling"]),
                "game_mode": bool(cfg["game_mode"]),
                "no_update_check": True,
                "hide_speed": False,
            },
        )

    async def _run_short_cmd(self, *args: str, timeout: float = 5.0) -> tuple[int, str]:
        proc: asyncio.subprocess.Process | None = None
        try:
            proc = await asyncio.create_subprocess_exec(
                *args,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=self._clean_env(),
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            return proc.returncode or 0, stdout.decode("utf-8", errors="replace").strip()
        except asyncio.TimeoutError:
            if proc is not None:
                with suppress(Exception):
                    proc.kill()
                    await proc.wait()
            return -1, "command timed out"
        except OSError as exc:
            return -1, str(exc)

    @staticmethod
    def _is_instance_lock_held() -> bool:
        # net-merge binds abstract socket @net-merge for single-instance locking.
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.3)
            try:
                sock.connect(INSTANCE_SOCKET)
                return True
            except OSError:
                return False

    @staticmethod
    def _is_net_merge_pid(pid: int) -> bool:
        # Guard against PID reuse: verify /proc/<pid>/cmdline matches our binary + `run`
        # (argv[1] is accepted so script-based test stubs work alongside the ELF binary).
        if pid <= 1 or pid == os.getpid():
            return False
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                argv = [a.decode("utf-8", errors="replace") for a in f.read().split(b"\0") if a]
        except OSError:
            return False
        return NET_MERGE_BIN in argv[:2] and "run" in argv[1:]

    @staticmethod
    def _write_pid_file(pid: int) -> None:
        with suppress(OSError):
            os.makedirs(RUNTIME_DIR, exist_ok=True)
            with open(ENGINE_PID_PATH, "w", encoding="utf-8") as f:
                f.write(f"{pid}\n")

    @staticmethod
    def _drop_off_marker() -> None:
        with suppress(OSError):
            os.makedirs(os.path.dirname(ENGINE_OFF_PATH), exist_ok=True)
            with open(ENGINE_OFF_PATH, "wb"):
                pass

    def _read_orphan_pids(self) -> list[int]:
        own_pid = self._proc.pid if self._is_proc_alive() and self._proc else None
        candidates: list[int] = []
        with suppress(OSError, ValueError):
            with open(ENGINE_PID_PATH, "r", encoding="utf-8") as f:
                candidates.append(int(f.read().strip()))
        with suppress(OSError, ValueError, TypeError, json.JSONDecodeError):
            with open(ENGINE_STATUS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and data.get("PID") is not None:
                candidates.append(int(data["PID"]))
        return [
            pid
            for pid in dict.fromkeys(candidates)
            if pid != own_pid and self._is_net_merge_pid(pid)
        ]

    async def _stop_orphan_engine(self, wait_timeout: float = 2.0) -> bool:
        pids = self._read_orphan_pids()
        lock_held = self._is_instance_lock_held()
        if not pids:
            if lock_held:
                # Lock is held by an external net-merge instance (e.g. standalone CLI/tray); leave it untouched.
                decky.logger.warning("Another net-merge instance holds @net-merge; leaving it untouched")
            else:
                _unlink(ENGINE_PID_PATH)
            return False

        decky.logger.warning(f"Stopping orphaned net-merge (pids={pids}, lock_held={lock_held})")
        self._drop_off_marker()
        for pid in pids:
            with suppress(OSError):
                os.kill(pid, signal.SIGTERM)

        for _ in range(max(1, int(wait_timeout / 0.1))):
            await asyncio.sleep(0.1)
            if not self._is_instance_lock_held() and not any(self._is_net_merge_pid(p) for p in pids):
                break

        still_alive = [p for p in pids if self._is_net_merge_pid(p)]
        if still_alive:
            for pid in still_alive:
                with suppress(OSError):
                    os.kill(pid, signal.SIGKILL)
            await asyncio.sleep(0.2)

        _unlink(ENGINE_PID_PATH, ENGINE_OFF_PATH)
        return True

    async def _run_cleanup(self, timeout: float = 2.0) -> None:
        if self._is_instance_lock_held() or not os.path.isfile(NET_MERGE_BIN):
            return
        code, out = await self._run_short_cmd(NET_MERGE_BIN, "cleanup", timeout=timeout)
        if code != 0:
            decky.logger.warning(f"net-merge cleanup exited with {code}: {out}")
        _unlink(ENGINE_STATUS_PATH)

    def _read_last_log_error(self) -> str:
        try:
            with open(ENGINE_LOG_PATH, "rb") as f:
                f.seek(max(0, os.fstat(f.fileno()).st_size - 16384))
                lines = [ln.strip() for ln in f.read(16384).decode("utf-8", errors="replace").splitlines() if ln.strip()]
        except OSError:
            return "net-merge exited unexpectedly"

        def humanize(msg: str) -> str:
            if "no usable ipv4 adapters" in msg.lower():
                return "No usable network connection found. Connect to Wi-Fi, USB tethering or Ethernet and try again."
            return msg

        for line in reversed(lines[-20:]):
            lower = line.lower()
            if "already running" in lower:
                return "Another net-merge instance is already running. Stop it and try again."
            if "error:" in lower:
                return humanize(line[lower.find("error:") + 6 :].strip())
        return humanize(lines[-1]) if lines else "net-merge exited unexpectedly"

    @staticmethod
    def _parse_iso_time(raw: Any) -> datetime | None:
        if not isinstance(raw, str) or not raw:
            return None
        with suppress(ValueError):
            dt = datetime.fromisoformat(raw[:-1] + "+00:00" if raw.endswith("Z") else raw)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        return None

    def _read_engine_status(self) -> dict[str, Any] | None:
        try:
            with open(ENGINE_STATUS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(data, dict):
            return None

        now = datetime.now(timezone.utc)
        updated_dt = self._parse_iso_time(data.get("Updated"))
        if updated_dt is None or (now - updated_dt).total_seconds() > 5.0:
            return None

        since_dt = self._parse_iso_time(data.get("Since"))
        adapters = [
            {
                "name": str(nic.get("Name", "")),
                "ip": str(nic.get("IP", "")),
                "state": str(nic.get("State", "checking")),
                "down_mbps": round(float(nic.get("LinkIn", 0.0) or 0.0) * 8.0 / 1_000_000.0, 1),
                "up_mbps": round(float(nic.get("LinkOut", 0.0) or 0.0) * 8.0 / 1_000_000.0, 1),
                "active_flows": int(nic.get("Active", 0) or 0),
                "weight": round(float(nic.get("Weight", 0.0) or 0.0), 2),
                "phone": bool(nic.get("Phone", False)),
                "cool_mbps": round(float(nic.get("CoolMbps", 0.0) or 0.0), 1),
            }
            for nic in (data.get("NICs") if isinstance(data.get("NICs"), list) else [])
            if isinstance(nic, dict) and nic.get("Present", True)
        ]
        return {
            "uptime_sec": max(0, int((now - since_dt).total_seconds())) if since_dt else 0,
            "ipv6_state": str(data.get("V6", "")),
            "adapters": adapters,
        }

    def _is_proc_alive(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    async def _watch_process(self, proc: asyncio.subprocess.Process) -> None:
        try:
            code = await proc.wait()
        except asyncio.CancelledError:
            return

        if self._proc is not proc or self._stopping or self._unloading:
            return
        self._proc = None
        _unlink(ENGINE_PID_PATH)

        if code == 0:
            decky.logger.info("net-merge stopped cleanly on its own")
            return

        err_msg = self._read_last_log_error()
        self._last_error = err_msg
        decky.logger.error(f"net-merge exited unexpectedly (code {code}): {err_msg}")
        if not self._is_instance_lock_held():
            await self._run_cleanup(timeout=2.0)
        with suppress(Exception):
            await asyncio.wait_for(decky.emit("net_merge_crashed", err_msg), timeout=1.0)

    async def _terminate_proc(self, proc: asyncio.subprocess.Process, term_timeout: float = 1.0) -> bool:
        if proc.returncode is not None:
            return True
        self._drop_off_marker()
        try:
            proc.terminate()
        except ProcessLookupError:
            return True
        try:
            await asyncio.wait_for(proc.wait(), timeout=term_timeout)
            return True
        except asyncio.TimeoutError:
            with suppress(ProcessLookupError, asyncio.TimeoutError):
                proc.kill()
                await asyncio.wait_for(proc.wait(), timeout=0.5)
            return False

    async def _start_locked(self, settings: dict[str, Any]) -> bool:
        if self._stopping or self._unloading:
            return False
        if self._is_proc_alive():
            self._last_error = None
            return True

        if not os.path.isfile(NET_MERGE_BIN):
            self._last_error = f"Binary not found at {NET_MERGE_BIN}"
            decky.logger.error(self._last_error)
            return False
        if not os.access(NET_MERGE_BIN, os.X_OK):
            try:
                os.chmod(NET_MERGE_BIN, 0o755)
            except OSError as exc:
                self._last_error = f"Cannot execute net-merge binary: {exc}"
                decky.logger.error(self._last_error)
                return False

        os.makedirs(RUNTIME_DIR, exist_ok=True)
        os.makedirs(LOG_DIR, exist_ok=True)
        if self._is_instance_lock_held() or self._read_orphan_pids():
            await self._stop_orphan_engine(wait_timeout=2.0)
        if self._is_instance_lock_held():
            self._last_error = "Another net-merge instance is already running. Stop it and try again."
            decky.logger.warning(self._last_error)
            return False

        await self._run_cleanup(timeout=2.0)
        if self._stopping or self._unloading:
            return False

        self._sync_engine_settings(settings)
        _unlink(ENGINE_STATUS_PATH, ENGINE_OFF_PATH, os.path.join(RUNTIME_DIR, "ctl", "quit"), ENGINE_LOG_PATH)

        ipv6 = settings["ipv6"] if settings.get("ipv6") in VALID_IPV6_MODES else "auto"
        phone_cooling = "true" if settings.get("phone_cooling") else "false"

        try:
            with open(ENGINE_LOG_PATH, "ab") as log_fd:
                proc = await asyncio.create_subprocess_exec(
                    NET_MERGE_BIN,
                    "run",
                    "-state-dir",
                    RUNTIME_DIR,
                    "-log",
                    ENGINE_LOG_PATH,
                    "-stats",
                    "0",
                    "-ipv6",
                    ipv6,
                    f"-phone-cooling={phone_cooling}",
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=log_fd,
                    env=self._clean_env(),
                )
        except OSError as exc:
            self._last_error = f"Failed to launch net-merge: {exc}"
            decky.logger.error(self._last_error)
            return False

        self._proc = proc
        self._watch_task = None
        self._write_pid_file(proc.pid)

        for _ in range(15):
            await asyncio.sleep(0.1)
            if self._stopping or self._unloading or self._read_engine_status() is not None:
                break
            if proc.returncode is not None:
                self._proc = None
                _unlink(ENGINE_PID_PATH)
                self._last_error = self._read_last_log_error()
                decky.logger.error(f"net-merge failed on startup: {self._last_error}")
                if "already running" not in self._last_error.lower() and not self._is_instance_lock_held():
                    await self._run_cleanup(timeout=2.0)
                return False

        if self._stopping or self._unloading:
            await self._terminate_proc(proc, term_timeout=1.0)
            self._proc = None
            _unlink(ENGINE_PID_PATH)
            return False

        self._watch_task = asyncio.create_task(self._watch_process(proc))
        self._last_error = None
        return True

    async def _stop_locked(
        self,
        term_timeout: float = 2.0,
        cleanup_timeout: float = 1.5,
        keep_stopping: bool = False,
    ) -> None:
        proc, watch_task = self._proc, self._watch_task
        self._stopping = True
        needs_cleanup = False
        began = time.monotonic()

        if proc is not None and proc.returncode is None:
            clean_exit = await self._terminate_proc(proc, term_timeout=term_timeout)
            decky.logger.info(
                f"net-merge {'exited cleanly' if clean_exit else 'killed'} after {time.monotonic() - began:.2f}s"
            )
            needs_cleanup = not clean_exit

        if watch_task is not None and not watch_task.done():
            watch_task.cancel()
            with suppress(asyncio.CancelledError, asyncio.TimeoutError):
                await asyncio.wait_for(watch_task, timeout=0.5)

        self._proc = None
        self._watch_task = None
        _unlink(ENGINE_PID_PATH, ENGINE_STATUS_PATH)

        if needs_cleanup:
            await self._run_cleanup(timeout=cleanup_timeout)
        self._stopping = keep_stopping or self._unloading

    def _build_status_response(self, settings: dict[str, Any] | None = None) -> dict[str, Any]:
        cfg = settings if settings is not None else self._load_settings()
        alive = self._is_proc_alive()
        st = self._read_engine_status() if alive else None
        return {
            "active": alive,
            "uptime_sec": st["uptime_sec"] if st else 0,
            "ipv6_state": st["ipv6_state"] if st else "",
            "game_mode": bool(cfg["game_mode"]),
            "phone_cooling": bool(cfg["phone_cooling"]),
            "ipv6": str(cfg["ipv6"]),
            "auto_start": bool(cfg["auto_start"]),
            "adapters": st["adapters"] if st else [],
            "last_error": self._last_error,
        }

    async def get_status(self) -> dict[str, Any]:
        return self._build_status_response()

    async def set_service_state(self, enable: bool) -> dict[str, Any]:
        self._cancel_autostart()
        async with self._lock:
            cfg = self._load_settings()
            self._last_error = None
            if enable:
                await self._start_locked(cfg)
            else:
                await self._stop_locked()
            return self._build_status_response(cfg)

    async def update_setting(self, key: str, value: Any) -> dict[str, Any]:
        if key not in ("game_mode", "phone_cooling", "ipv6", "auto_start"):
            return self._build_status_response()
        async with self._lock:
            cfg = self._load_settings()
            if key == "ipv6":
                if not isinstance(value, str) or value not in VALID_IPV6_MODES:
                    return self._build_status_response(cfg)
                cfg["ipv6"] = value
            else:
                cfg[key] = bool(value)

            self._save_settings(cfg)
            self._sync_engine_settings(cfg)
            if key != "auto_start" and self._is_proc_alive():
                await self._stop_locked()
                if not self._unloading:
                    await self._start_locked(cfg)
            return self._build_status_response(cfg)

    async def reset_routes(self) -> dict[str, Any]:
        async with self._lock:
            cfg = self._load_settings()
            was_running = self._is_proc_alive()
            if was_running:
                await self._stop_locked()
            await self._run_cleanup()
            self._last_error = None
            if was_running and not self._unloading:
                await self._start_locked(cfg)
            return self._build_status_response(cfg)

    async def dismiss_error(self) -> dict[str, Any]:
        self._last_error = None
        return self._build_status_response()

    async def _auto_start_when_ready(self) -> None:
        try:
            for _ in range(22):
                await asyncio.sleep(2.0)
                if self._stopping or self._unloading or self._is_proc_alive():
                    return
                if self._has_ipv4_default_route():
                    async with self._lock:
                        if not self._stopping and not self._unloading and not self._is_proc_alive():
                            cfg = self._load_settings()
                            if cfg["auto_start"]:
                                decky.logger.info("Auto-starting net-merge after IPv4 route appeared")
                                await self._start_locked(cfg)
                    return
            decky.logger.info("Skipping auto-start: no IPv4 network available within 45s")
        except asyncio.CancelledError:
            return
        finally:
            if self._autostart_task is asyncio.current_task():
                self._autostart_task = None

    async def _main(self) -> None:
        os.makedirs(SETTINGS_DIR, exist_ok=True)
        os.makedirs(RUNTIME_DIR, exist_ok=True)
        os.makedirs(LOG_DIR, exist_ok=True)
        decky.logger.info("Net-Merge plugin initializing")
        async with self._lock:
            if self._stopping or self._unloading:
                return
            await self._stop_orphan_engine(wait_timeout=2.0)
            await self._run_cleanup(timeout=2.0)
            cfg = self._load_settings()
            if cfg["auto_start"] and not self._stopping and not self._unloading:
                if self._has_ipv4_default_route():
                    decky.logger.info("Auto-starting net-merge on plugin load")
                    await self._start_locked(cfg)
                else:
                    decky.logger.info("Waiting for IPv4 network before auto-starting net-merge")
                    self._autostart_task = asyncio.create_task(self._auto_start_when_ready())

    def _force_kill_engine(self) -> None:
        proc, self._proc = self._proc, None
        if proc is not None and proc.returncode is None:
            with suppress(ProcessLookupError):
                proc.kill()
        for pid in self._read_orphan_pids():
            with suppress(OSError):
                os.kill(pid, signal.SIGKILL)
        _unlink(ENGINE_PID_PATH)

    async def _unload(self) -> None:
        began = time.monotonic()
        self._unloading = True
        self._stopping = True
        self._cancel_autostart()
        decky.logger.info("Net-Merge plugin unloading")

        async def _do_unload() -> None:
            try:
                await asyncio.wait_for(self._lock.acquire(), timeout=0.5)
            except asyncio.TimeoutError:
                decky.logger.warning("Timed out waiting for lock during unload; stopping directly")
                proc, self._proc = self._proc, None
                if proc is not None and proc.returncode is None:
                    await self._terminate_proc(proc, term_timeout=1.0)
                _unlink(ENGINE_PID_PATH)
                return
            try:
                await self._stop_locked(term_timeout=1.0, cleanup_timeout=1.0, keep_stopping=True)
            finally:
                self._lock.release()

        try:
            await asyncio.wait_for(_do_unload(), timeout=UNLOAD_DEADLINE_SEC)
        except Exception as exc:
            decky.logger.error(f"Unload deadline/error ({exc!r}); force-killing net-merge")
            self._force_kill_engine()
        decky.logger.info(f"Net-Merge plugin unloaded in {time.monotonic() - began:.2f}s")
