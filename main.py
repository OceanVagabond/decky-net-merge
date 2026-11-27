import asyncio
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
ENGINE_LOG_PATH = os.path.join(RUNTIME_DIR, "net-merge.log")
ENGINE_PID_PATH = os.path.join(RUNTIME_DIR, "engine.pid")

VALID_IPV6_MODES = ("auto", "off", "on")

# Hard upper bound for _unload(): Decky SIGKILLs a plugin that is still alive 5s after the stop request.
UNLOAD_DEADLINE_SEC = 3.5

DEFAULT_SETTINGS: dict[str, Any] = {
    "version": 1,
    "game_mode": False,
    "phone_cooling": False,
    "ipv6": "auto",
    "auto_start": False,
}


class Plugin:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._proc: asyncio.subprocess.Process | None = None
        self._watch_task: asyncio.Task[None] | None = None
        self._autostart_task: asyncio.Task[None] | None = None
        self._stopping: bool = False
        self._last_error: str | None = None

    @staticmethod
    def _has_ipv4_default_route() -> bool:
        try:
            with open("/proc/net/route", "r", encoding="utf-8") as f:
                lines = f.readlines()
            for line in lines[1:]:
                parts = line.split()
                if len(parts) < 4:
                    continue
                iface, dest, _, flags = parts[0], parts[1], parts[2], parts[3]
                if iface in ("lo", "net-merge"):
                    continue
                if dest == "00000000" and (int(flags, 16) & 0x1) != 0:
                    return True
        except (OSError, ValueError):
            pass
        return False

    def _cancel_autostart(self) -> None:
        task = self._autostart_task
        self._autostart_task = None
        if task is not None and not task.done():
            task.cancel()

    @staticmethod
    def _clean_env() -> dict[str, str]:
        env = os.environ.copy()
        # Strip Steam / Gamescope / PyInstaller variables that can break child binaries
        for var in ("LD_LIBRARY_PATH", "LD_PRELOAD", "PYTHONPATH", "PYTHONHOME"):
            env.pop(var, None)
        env["PATH"] = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
        return env

    def _ensure_dirs(self) -> None:
        for path in (SETTINGS_DIR, RUNTIME_DIR, LOG_DIR):
            os.makedirs(path, exist_ok=True)

    def _load_settings(self) -> dict[str, Any]:
        settings = DEFAULT_SETTINGS.copy()
        try:
            with open(PLUGIN_SETTINGS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                settings["game_mode"] = bool(data.get("game_mode", False))
                settings["phone_cooling"] = bool(data.get("phone_cooling", False))
                ipv6 = data.get("ipv6", "auto")
                settings["ipv6"] = ipv6 if ipv6 in VALID_IPV6_MODES else "auto"
                settings["auto_start"] = bool(data.get("auto_start", False))
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            pass
        return settings

    def _save_settings(self, settings: dict[str, Any]) -> None:
        self._ensure_dirs()
        payload = {
            "version": 1,
            "game_mode": bool(settings.get("game_mode", False)),
            "phone_cooling": bool(settings.get("phone_cooling", False)),
            "ipv6": settings.get("ipv6") if settings.get("ipv6") in VALID_IPV6_MODES else "auto",
            "auto_start": bool(settings.get("auto_start", False)),
        }
        self._atomic_write_json(PLUGIN_SETTINGS_PATH, payload)

    def _sync_engine_settings(self, settings: dict[str, Any]) -> None:
        self._ensure_dirs()
        # net-merge reads game_mode and phone_cooling from <state-dir>/settings.json on boot
        engine_payload = {
            "version": 1,
            "phone_cooling": bool(settings.get("phone_cooling", False)),
            "game_mode": bool(settings.get("game_mode", False)),
            "no_update_check": True,
            "hide_speed": False,
        }
        self._atomic_write_json(ENGINE_SETTINGS_PATH, engine_payload)

    @staticmethod
    def _atomic_write_json(target_path: str, payload: dict[str, Any]) -> None:
        tmp_path = target_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
            f.write("\n")
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, target_path)

    async def _run_short_cmd(self, *args: str, timeout: float = 5.0) -> tuple[int, str]:
        try:
            proc = await asyncio.create_subprocess_exec(
                *args,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=self._clean_env(),
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            out = stdout.decode("utf-8", errors="replace").strip()
            return proc.returncode or 0, out
        except asyncio.TimeoutError:
            try:
                proc.kill()
                await proc.wait()
            except Exception:
                pass
            return -1, "command timed out"
        except OSError as exc:
            return -1, str(exc)

    @staticmethod
    def _is_instance_lock_held() -> bool:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.settimeout(0.3)
            sock.connect(b"\0net-merge")
            return True
        except OSError:
            return False
        finally:
            try:
                sock.close()
            except OSError:
                pass

    @staticmethod
    def _is_net_merge_pid(pid: int) -> bool:
        # Strict match so a recycled PID can never make us signal an unrelated process (or ourselves):
        # the process must be OUR engine binary started with the `run` subcommand.
        # (argv[1] is also accepted so script-based test doubles work; the real engine is an ELF binary.)
        if pid <= 1 or pid == os.getpid():
            return False
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                argv = [a.decode("utf-8", errors="replace") for a in f.read().split(b"\0") if a]
        except OSError:
            return False
        return NET_MERGE_BIN in argv[:2] and "run" in argv[1:]

    def _read_orphan_pids(self) -> list[int]:
        own_pid = self._proc.pid if self._is_proc_alive() and self._proc is not None else None
        candidates: list[int] = []

        try:
            with open(ENGINE_PID_PATH, "r", encoding="utf-8") as f:
                raw_pid = f.read().strip()
            if raw_pid:
                candidates.append(int(raw_pid))
        except (OSError, ValueError):
            pass

        try:
            with open(ENGINE_STATUS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and data.get("PID") is not None:
                candidates.append(int(data["PID"]))
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            pass

        seen: set[int] = set()
        result: list[int] = []
        for pid in candidates:
            if pid == own_pid or pid in seen:
                continue
            seen.add(pid)
            if self._is_net_merge_pid(pid):
                result.append(pid)
        return result

    @staticmethod
    def _write_pid_file(pid: int) -> None:
        try:
            with open(ENGINE_PID_PATH, "w", encoding="utf-8") as f:
                f.write(f"{pid}\n")
        except OSError:
            pass

    @staticmethod
    def _remove_pid_file() -> None:
        try:
            os.remove(ENGINE_PID_PATH)
        except OSError:
            pass

    @staticmethod
    def _drop_off_marker() -> None:
        ctl_dir = os.path.join(RUNTIME_DIR, "ctl")
        try:
            os.makedirs(ctl_dir, exist_ok=True)
            with open(os.path.join(ctl_dir, "off"), "wb"):
                pass
        except OSError:
            pass

    async def _stop_orphan_engine(self, wait_timeout: float = 2.0) -> bool:
        pids = self._read_orphan_pids()
        lock_held = self._is_instance_lock_held()
        if not pids and not lock_held:
            self._remove_pid_file()
            return False
        if not pids:
            # The single-instance lock is held by an engine we did not start (e.g. a standalone
            # `net-merge tray`/service). We must not touch it; starting will report a clear error.
            decky.logger.warning("Another net-merge instance holds the lock; leaving it untouched")
            return False

        decky.logger.warning(f"Stopping orphaned net-merge instance (pids={pids}, lock_held={lock_held})")
        self._drop_off_marker()
        for pid in pids:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass

        steps = max(1, int(wait_timeout / 0.1))
        for _ in range(steps):
            await asyncio.sleep(0.1)
            if not self._is_instance_lock_held() and not any(self._is_net_merge_pid(pid) for pid in pids):
                break

        still_alive = [pid for pid in pids if self._is_net_merge_pid(pid)]
        if still_alive:
            for pid in still_alive:
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
            await asyncio.sleep(0.2)

        self._remove_pid_file()
        try:
            os.remove(os.path.join(RUNTIME_DIR, "ctl", "off"))
        except OSError:
            pass
        return True

    async def _run_cleanup(self, timeout: float = 2.0) -> None:
        if self._is_instance_lock_held():
            decky.logger.warning("Skipping net-merge cleanup while single-instance lock is active")
            return
        if not os.path.isfile(NET_MERGE_BIN):
            return
        code, out = await self._run_short_cmd(NET_MERGE_BIN, "cleanup", timeout=timeout)
        if code != 0:
            decky.logger.warning(f"net-merge cleanup exited with {code}: {out}")
        try:
            os.remove(ENGINE_STATUS_PATH)
        except FileNotFoundError:
            pass
        except OSError as exc:
            decky.logger.warning(f"failed removing stale status.json: {exc}")

    def _read_last_log_error(self) -> str:
        try:
            with open(ENGINE_LOG_PATH, "rb") as f:
                size = os.fstat(f.fileno()).st_size
                f.seek(max(0, size - 16384))
                raw = f.read(16384)
            text = raw.decode("utf-8", errors="replace")
            lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        except OSError:
            return "net-merge exited unexpectedly"

        for line in reversed(lines[-20:]):
            lower = line.lower()
            if "already running" in lower:
                return "Another net-merge instance is already running. Stop it and try again."
            if "error:" in lower:
                idx = lower.find("error:")
                return self._friendly_error(line[idx + len("error:") :].strip())
        return self._friendly_error(lines[-1]) if lines else "net-merge exited unexpectedly"

    @staticmethod
    def _friendly_error(raw: str) -> str:
        lower = raw.lower()
        if "no usable ipv4 adapters" in lower:
            return "No usable network connection found. Connect to Wi-Fi, USB tethering or Ethernet and try again."
        return raw

    @staticmethod
    def _parse_iso_time(raw: Any) -> datetime | None:
        if not isinstance(raw, str) or not raw:
            return None
        try:
            cleaned = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
            dt = datetime.fromisoformat(cleaned)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        except ValueError:
            return None

    def _read_engine_status(self) -> dict[str, Any] | None:
        try:
            with open(ENGINE_STATUS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return None

        if not isinstance(data, dict):
            return None

        now = datetime.now(timezone.utc)
        updated_dt = self._parse_iso_time(data.get("Updated"))
        if updated_dt is None or (now - updated_dt).total_seconds() > 5.0:
            return None

        since_dt = self._parse_iso_time(data.get("Since"))
        uptime_sec = max(0, int((now - since_dt).total_seconds())) if since_dt else 0

        adapters: list[dict[str, Any]] = []
        raw_nics = data.get("NICs")
        if isinstance(raw_nics, list):
            for nic in raw_nics:
                if not isinstance(nic, dict):
                    continue
                if not nic.get("Present", True):
                    continue
                link_in = float(nic.get("LinkIn", 0.0) or 0.0)
                link_out = float(nic.get("LinkOut", 0.0) or 0.0)
                rate_in = float(nic.get("RateIn", 0.0) or 0.0)
                rate_out = float(nic.get("RateOut", 0.0) or 0.0)
                adapters.append(
                    {
                        "name": str(nic.get("Name", "")),
                        "ip": str(nic.get("IP", "")),
                        "state": str(nic.get("State", "checking")),
                        "state6": str(nic.get("State6", "-")),
                        "down_mbps": round(link_in * 8.0 / 1_000_000.0, 1),
                        "up_mbps": round(link_out * 8.0 / 1_000_000.0, 1),
                        "merged_mbps": round((rate_in + rate_out) * 8.0 / 1_000_000.0, 1),
                        "active_flows": int(nic.get("Active", 0) or 0),
                        "total_flows": int(nic.get("Total", 0) or 0),
                        "weight": round(float(nic.get("Weight", 0.0) or 0.0), 2),
                        "phone": bool(nic.get("Phone", False)),
                        "cool_mbps": round(float(nic.get("CoolMbps", 0.0) or 0.0), 1),
                        "limit_mbps": round(float(nic.get("LimitMbps", 0.0) or 0.0), 1),
                    }
                )

        return {
            "uptime_sec": uptime_sec,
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

        if self._proc is proc and not self._stopping and code == 0:
            # Clean exit on its own (e.g. `net-merge off` from a terminal): not a crash, nothing to report.
            self._proc = None
            self._remove_pid_file()
            decky.logger.info("net-merge stopped on its own (clean exit)")
            return

        if self._proc is proc and not self._stopping:
            self._proc = None
            self._remove_pid_file()
            err_msg = self._read_last_log_error()
            self._last_error = err_msg
            decky.logger.error(f"net-merge exited unexpectedly (code {code}): {err_msg}")
            if not self._is_instance_lock_held():
                await self._run_cleanup(timeout=2.0)
            try:
                await asyncio.wait_for(decky.emit("net_merge_crashed", err_msg), timeout=1.0)
            except Exception:
                pass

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
            try:
                proc.kill()
                await asyncio.wait_for(proc.wait(), timeout=0.5)
            except (ProcessLookupError, asyncio.TimeoutError):
                pass
            return False

    async def _start_locked(self, settings: dict[str, Any]) -> bool:
        if self._stopping:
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

        self._ensure_dirs()
        if self._is_instance_lock_held() or self._read_orphan_pids():
            await self._stop_orphan_engine(wait_timeout=2.0)
        if not self._is_instance_lock_held():
            await self._run_cleanup(timeout=2.0)

        self._sync_engine_settings(settings)

        # Clear stale status and off/quit markers prior to launch
        for stale in (
            ENGINE_STATUS_PATH,
            os.path.join(RUNTIME_DIR, "ctl", "off"),
            os.path.join(RUNTIME_DIR, "ctl", "quit"),
        ):
            try:
                os.remove(stale)
            except OSError:
                pass

        ipv6 = settings.get("ipv6", "auto")
        if ipv6 not in VALID_IPV6_MODES:
            ipv6 = "auto"
        phone_cooling = "true" if settings.get("phone_cooling", False) else "false"

        log_fd = None
        try:
            log_fd = open(ENGINE_LOG_PATH, "wb")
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
                stdout=log_fd,
                stderr=log_fd,
                env=self._clean_env(),
            )
        except OSError as exc:
            self._last_error = f"Failed to launch net-merge: {exc}"
            decky.logger.error(self._last_error)
            return False
        finally:
            if log_fd is not None:
                try:
                    log_fd.close()
                except OSError:
                    pass

        self._proc = proc
        self._watch_task = None
        self._write_pid_file(proc.pid)

        # Wait briefly for either status.json creation or fast-fail exit (e.g. no active NICs)
        for _ in range(15):
            await asyncio.sleep(0.1)
            if self._stopping:
                await self._terminate_proc(proc, term_timeout=1.0)
                self._proc = None
                self._remove_pid_file()
                return False
            if proc.returncode is not None:
                self._proc = None
                self._remove_pid_file()
                self._last_error = self._read_last_log_error()
                decky.logger.error(f"net-merge failed on startup: {self._last_error}")
                if "already running" not in (self._last_error or "").lower() and not self._is_instance_lock_held():
                    await self._run_cleanup(timeout=2.0)
                return False
            if self._read_engine_status() is not None:
                break

        if self._stopping:
            await self._terminate_proc(proc, term_timeout=1.0)
            self._proc = None
            self._remove_pid_file()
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
        proc = self._proc
        watch_task = self._watch_task
        self._stopping = True
        needs_cleanup = False
        began = time.monotonic()

        if proc is not None and proc.returncode is None:
            # Drop graceful off marker and send SIGTERM so net-merge tears down TUN & routes cleanly
            clean_exit = await self._terminate_proc(proc, term_timeout=term_timeout)
            decky.logger.info(
                f"net-merge {'exited cleanly' if clean_exit else 'had to be killed'} after {time.monotonic() - began:.2f}s"
            )
            if not clean_exit:
                decky.logger.warning(
                    f"net-merge did not exit within {term_timeout:.1f}s on SIGTERM; killing and cleaning routes"
                )
                needs_cleanup = True

        if watch_task is not None and not watch_task.done():
            watch_task.cancel()
            try:
                await asyncio.wait_for(watch_task, timeout=0.5)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                pass

        self._proc = None
        self._watch_task = None
        self._remove_pid_file()

        try:
            os.remove(ENGINE_STATUS_PATH)
        except OSError:
            pass

        if needs_cleanup:
            await self._run_cleanup(timeout=cleanup_timeout)

        self._stopping = keep_stopping

    def _build_status_response(self, settings: dict[str, Any] | None = None) -> dict[str, Any]:
        cfg = settings if settings is not None else self._load_settings()
        alive = self._is_proc_alive()
        engine_st = self._read_engine_status() if alive else None

        return {
            "active": alive,
            "uptime_sec": engine_st["uptime_sec"] if engine_st else 0,
            "ipv6_state": engine_st["ipv6_state"] if engine_st else "",
            "game_mode": bool(cfg.get("game_mode", False)),
            "phone_cooling": bool(cfg.get("phone_cooling", False)),
            "ipv6": str(cfg.get("ipv6", "auto")),
            "auto_start": bool(cfg.get("auto_start", False)),
            "adapters": engine_st["adapters"] if engine_st else [],
            "last_error": self._last_error,
        }

    async def get_status(self) -> dict[str, Any]:
        return self._build_status_response()

    async def set_service_state(self, enable: bool) -> dict[str, Any]:
        self._cancel_autostart()
        want = bool(enable)
        async with self._lock:
            settings = self._load_settings()
            if want:
                self._last_error = None
                await self._start_locked(settings)
            else:
                self._last_error = None
                await self._stop_locked()
            return self._build_status_response(settings)

    async def update_setting(self, key: str, value: Any) -> dict[str, Any]:
        if key not in ("game_mode", "phone_cooling", "ipv6", "auto_start"):
            return self._build_status_response()

        async with self._lock:
            settings = self._load_settings()
            if key == "ipv6":
                if not isinstance(value, str) or value not in VALID_IPV6_MODES:
                    return self._build_status_response(settings)
                settings["ipv6"] = value
            else:
                settings[key] = bool(value)

            self._save_settings(settings)
            self._sync_engine_settings(settings)

            if key != "auto_start" and self._is_proc_alive():
                await self._stop_locked()
                await self._start_locked(settings)

            return self._build_status_response(settings)

    async def reset_routes(self) -> dict[str, Any]:
        async with self._lock:
            settings = self._load_settings()
            was_running = self._is_proc_alive()
            if was_running:
                await self._stop_locked()
            await self._run_cleanup()
            self._last_error = None
            if was_running:
                await self._start_locked(settings)
            return self._build_status_response(settings)

    async def dismiss_error(self) -> dict[str, Any]:
        self._last_error = None
        return self._build_status_response()

    async def _auto_start_when_ready(self) -> None:
        try:
            for attempt in range(23):
                if self._stopping or self._is_proc_alive():
                    return
                if self._has_ipv4_default_route():
                    async with self._lock:
                        if self._stopping or self._is_proc_alive():
                            return
                        settings = self._load_settings()
                        if not settings.get("auto_start", False):
                            return
                        decky.logger.info("Auto-starting net-merge on plugin load")
                        await self._start_locked(settings)
                    return
                if attempt < 22:
                    await asyncio.sleep(2.0)
            decky.logger.info("Skipping auto-start: no IPv4 network available within 45s")
        except asyncio.CancelledError:
            return
        finally:
            if self._autostart_task is asyncio.current_task():
                self._autostart_task = None

    async def _main(self) -> None:
        self._ensure_dirs()
        decky.logger.info("Net-Merge plugin initializing")
        async with self._lock:
            if self._stopping:
                return
            await self._stop_orphan_engine(wait_timeout=2.0)
            # Clean up any leftover TUN routes from a previous unclean shutdown
            await self._run_cleanup(timeout=2.0)
            settings = self._load_settings()
            if settings.get("auto_start", False) and not self._stopping:
                if self._has_ipv4_default_route():
                    decky.logger.info("Auto-starting net-merge on plugin load")
                    await self._start_locked(settings)
                else:
                    decky.logger.info("Waiting for IPv4 network before auto-starting net-merge")
                    self._autostart_task = asyncio.create_task(self._auto_start_when_ready())

    def _force_kill_engine(self) -> None:
        # Last resort, fully synchronous: never leave an engine behind that nobody supervises.
        proc = self._proc
        self._proc = None
        if proc is not None and proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        for pid in self._read_orphan_pids():
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        self._remove_pid_file()

    async def _unload_inner(self) -> None:
        try:
            await asyncio.wait_for(self._lock.acquire(), timeout=0.5)
        except asyncio.TimeoutError:
            decky.logger.warning("Timed out waiting for lock during unload; stopping net-merge directly")
            proc = self._proc
            self._proc = None
            if proc is not None and proc.returncode is None:
                await self._terminate_proc(proc, term_timeout=1.0)
            self._remove_pid_file()
            return

        try:
            await self._stop_locked(term_timeout=1.0, cleanup_timeout=1.0, keep_stopping=True)
        finally:
            self._lock.release()

    async def _unload(self) -> None:
        began = time.monotonic()
        self._stopping = True
        self._cancel_autostart()
        decky.logger.info("Net-Merge plugin unloading")
        try:
            await asyncio.wait_for(self._unload_inner(), timeout=UNLOAD_DEADLINE_SEC)
        except asyncio.TimeoutError:
            decky.logger.error(f"Unload exceeded {UNLOAD_DEADLINE_SEC}s; force-killing net-merge")
            self._force_kill_engine()
        except Exception as exc:  # never let an unexpected error keep the plugin process alive
            decky.logger.error(f"Unload failed ({exc!r}); force-killing net-merge")
            self._force_kill_engine()
        decky.logger.info(f"Net-Merge plugin unloaded in {time.monotonic() - began:.2f}s")
