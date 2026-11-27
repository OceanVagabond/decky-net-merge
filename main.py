import asyncio
from datetime import datetime, timezone
import json
import os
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

LEGACY_SERVICE_NAME = "net-merge.service"
VALID_IPV6_MODES = ("auto", "off", "on")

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
        self._stopping: bool = False
        self._last_error: str | None = None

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

    async def _run_cleanup(self) -> None:
        if not os.path.isfile(NET_MERGE_BIN):
            return
        code, out = await self._run_short_cmd(NET_MERGE_BIN, "cleanup", timeout=5.0)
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
            with open(ENGINE_LOG_PATH, "r", encoding="utf-8", errors="replace") as f:
                lines = [ln.strip() for ln in f.readlines() if ln.strip()]
        except OSError:
            return "net-merge exited unexpectedly"

        for line in reversed(lines[-20:]):
            lower = line.lower()
            if "error:" in lower:
                idx = lower.find("error:")
                return line[idx + len("error:") :].strip()
            if "already running" in lower:
                return line
        return lines[-1] if lines else "net-merge exited unexpectedly"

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

        if self._proc is proc and not self._stopping:
            self._proc = None
            err_msg = self._read_last_log_error()
            self._last_error = err_msg
            decky.logger.error(f"net-merge exited unexpectedly (code {code}): {err_msg}")
            await self._run_cleanup()
            try:
                await decky.emit("net_merge_crashed", err_msg)
            except Exception:
                pass

    async def _start_locked(self, settings: dict[str, Any]) -> bool:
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

        try:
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
                stderr=asyncio.subprocess.DEVNULL,
                env=self._clean_env(),
                start_new_session=True,
            )
        except OSError as exc:
            self._last_error = f"Failed to launch net-merge: {exc}"
            decky.logger.error(self._last_error)
            return False

        self._stopping = False
        self._proc = proc
        self._watch_task = asyncio.create_task(self._watch_process(proc))

        # Wait briefly for either status.json creation or fast-fail exit (e.g. no active NICs)
        for _ in range(15):
            await asyncio.sleep(0.1)
            if proc.returncode is not None:
                self._proc = None
                self._last_error = self._read_last_log_error()
                decky.logger.error(f"net-merge failed on startup: {self._last_error}")
                await self._run_cleanup()
                return False
            if self._read_engine_status() is not None:
                self._last_error = None
                return True

        self._last_error = None
        return True

    async def _stop_locked(self) -> None:
        proc = self._proc
        watch_task = self._watch_task
        self._stopping = True

        if proc is not None and proc.returncode is None:
            # Drop graceful off marker and send SIGTERM so net-merge tears down TUN & routes cleanly
            ctl_dir = os.path.join(RUNTIME_DIR, "ctl")
            try:
                os.makedirs(ctl_dir, exist_ok=True)
                with open(os.path.join(ctl_dir, "off"), "wb"):
                    pass
            except OSError:
                pass

            try:
                proc.terminate()
            except ProcessLookupError:
                pass

            try:
                await asyncio.wait_for(proc.wait(), timeout=4.0)
            except asyncio.TimeoutError:
                decky.logger.warning("net-merge did not exit within 4s on SIGTERM; killing and cleaning routes")
                try:
                    proc.kill()
                    await proc.wait()
                except ProcessLookupError:
                    pass
                await self._run_cleanup()

        if watch_task is not None and not watch_task.done():
            watch_task.cancel()
            try:
                await watch_task
            except asyncio.CancelledError:
                pass

        self._proc = None
        self._watch_task = None
        self._stopping = False

        try:
            os.remove(ENGINE_STATUS_PATH)
        except OSError:
            pass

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

    async def _migration(self) -> None:
        self._ensure_dirs()
        # Migrate legacy /home/<user>/.cache/net-merge/settings.json if plugin settings do not exist yet
        legacy_settings = os.path.join(decky.DECKY_USER_HOME, ".cache", "net-merge", "settings.json")
        if not os.path.exists(PLUGIN_SETTINGS_PATH) and os.path.isfile(legacy_settings):
            try:
                with open(legacy_settings, "r", encoding="utf-8") as f:
                    old = json.load(f)
                if isinstance(old, dict):
                    migrated = DEFAULT_SETTINGS.copy()
                    migrated["game_mode"] = bool(old.get("game_mode", False))
                    migrated["phone_cooling"] = bool(old.get("phone_cooling", False))
                    self._save_settings(migrated)
                    decky.logger.info(f"Migrated legacy net-merge settings from {legacy_settings}")
            except (OSError, json.JSONDecodeError) as exc:
                decky.logger.warning(f"Could not migrate legacy settings: {exc}")

        # Stop legacy external systemd unit if present so it does not hold @net-merge socket
        code, _ = await self._run_short_cmd("/usr/bin/systemctl", "is-active", "--quiet", LEGACY_SERVICE_NAME)
        if code == 0:
            decky.logger.info("Stopping legacy external net-merge.service")
            await self._run_short_cmd("/usr/bin/systemctl", "disable", "--now", LEGACY_SERVICE_NAME)

    async def _main(self) -> None:
        self._ensure_dirs()
        decky.logger.info("Net-Merge plugin initializing")
        async with self._lock:
            # Clean up any leftover TUN routes from a previous unclean shutdown
            await self._run_cleanup()
            settings = self._load_settings()
            if settings.get("auto_start", False):
                decky.logger.info("Auto-starting net-merge on plugin load")
                await self._start_locked(settings)

    async def _unload(self) -> None:
        decky.logger.info("Net-Merge plugin unloading")
        async with self._lock:
            await self._stop_locked()
            await self._run_cleanup()
