"""Lifecycle tests for main.py's Plugin using a fake `decky` module and a fake net-merge engine.

Run from anywhere:  python3 tests/lifecycle_harness.py [path/to/main.py]

No root, no real network, no Decky required. Process-based checks (orphan handling, PID-reuse safety)
need /proc and are skipped on platforms without it (macOS).
"""
import asyncio
import atexit
import importlib.util
import logging
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
MAIN_PY = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "..", "main.py")
ROOT = tempfile.mkdtemp(prefix="nm-harness-")
atexit.register(shutil.rmtree, ROOT, True)

PLUGIN_DIR = os.path.join(ROOT, "plugin")
SETTINGS = os.path.join(ROOT, "settings")
RUNTIME = os.path.join(ROOT, "runtime")
LOGS = os.path.join(ROOT, "logs")
for d in (PLUGIN_DIR, os.path.join(PLUGIN_DIR, "bin"), SETTINGS, RUNTIME, LOGS):
    os.makedirs(d, exist_ok=True)

logging.basicConfig(level=logging.WARNING, format="    [plugin %(levelname)s] %(message)s")
decky = types.ModuleType("decky")
decky.DECKY_PLUGIN_DIR = PLUGIN_DIR
decky.DECKY_PLUGIN_SETTINGS_DIR = SETTINGS
decky.DECKY_PLUGIN_RUNTIME_DIR = RUNTIME
decky.DECKY_PLUGIN_LOG_DIR = LOGS
decky.DECKY_USER_HOME = ROOT
decky.logger = logging.getLogger("decky")


async def _emit(*_a, **_k):
    return None


decky.emit = _emit
sys.modules["decky"] = decky

spec = importlib.util.spec_from_file_location("plugin_main", MAIN_PY)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
mod.INSTANCE_SOCKET = f"\0net-merge-harness-{os.getpid()}".encode("utf-8")

ENGINE = os.path.join(PLUGIN_DIR, "bin", "net-merge")
HAS_PROC = os.path.isdir("/proc/self")

# Fake engine: writes a fresh status.json every 0.1s. MODE decides how it reacts to SIGTERM.
ENGINE_TMPL = r"""#!/bin/bash
MODE="%s"
STATE=""
LOG=""
while [ $# -gt 0 ]; do
  case "$1" in
    cleanup) exit 0 ;;
    -state-dir) STATE="$2"; shift ;;
    -log) LOG="$2"; shift ;;
  esac
  shift
done
exec >>"$LOG" 2>&1
echo "net-merge is ON"
if [ "$MODE" = "ignore" ]; then trap '' TERM; else trap 'echo "net-merge is OFF."; exit 0' TERM; fi
while true; do
  NOW=$(date -u +%%Y-%%m-%%dT%%H:%%M:%%SZ)
  printf '{"PID":%%d,"Mode":"system-wide","V6":"auto","Since":"%%s","Updated":"%%s","NICs":[{"Name":"wlan0","IP":"192.168.0.2","State":"up","Present":true,"Active":3,"Total":9,"Weight":1}]}' $$ "$NOW" "$NOW" > "$STATE/status.json.tmp" && mv "$STATE/status.json.tmp" "$STATE/status.json"
  sleep 0.1
done
"""

results = []


def write_engine(mode: str) -> None:
    with open(ENGINE, "w") as f:
        f.write(ENGINE_TMPL % mode)
    os.chmod(ENGINE, os.stat(ENGINE).st_mode | stat.S_IXUSR)


def record(name: str, ok: bool, detail: str) -> None:
    results.append((name, ok, detail))
    print(f"  -> {'PASS' if ok else 'FAIL'}: {name} ({detail})")


def skip(name: str, why: str) -> None:
    print(f"  -> SKIP: {name} ({why})")


async def scenario(name: str, mode: str, limit: float) -> None:
    print(f"\n== {name} (engine MODE={mode}, unload budget < {limit}s) ==")
    write_engine(mode)
    p = mod.Plugin()
    async with p._lock:
        ok = await p._start_locked(p._load_settings())
    if not ok:
        record(name, False, "engine failed to start in harness")
        return
    t1 = time.monotonic()
    await p._unload()
    dt = time.monotonic() - t1
    alive = p._is_proc_alive()
    record(name, dt < limit and not alive, f"unload={dt:.2f}s engine_alive={alive}")


async def scenario_race() -> None:
    print("\n== unload while start is in progress ==")
    write_engine("polite")
    p = mod.Plugin()

    async def starter():
        async with p._lock:
            return await p._start_locked(p._load_settings())

    st = asyncio.create_task(starter())
    await asyncio.sleep(0.25)
    t1 = time.monotonic()
    await p._unload()
    dt = time.monotonic() - t1
    await st
    record("unload during startup", dt < 3.5 and not p._is_proc_alive(), f"unload={dt:.2f}s")


async def scenario_toggle() -> None:
    print("\n== rapid toggle on/off/on/off ==")
    write_engine("polite")
    p = mod.Plugin()
    a = await p.set_service_state(True)
    b = await p.set_service_state(False)
    c = await p.set_service_state(True)
    d = await p.set_service_state(False)
    states = [a["active"], b["active"], c["active"], d["active"]]
    log_in_logdir = os.path.dirname(mod.ENGINE_LOG_PATH) == LOGS and os.path.isfile(mod.ENGINE_LOG_PATH)
    record(
        "toggle sequence",
        states == [True, False, True, False] and not p._is_proc_alive() and log_in_logdir,
        f"states={states} log_in_logdir={log_in_logdir}",
    )


async def scenario_clean_exit() -> None:
    print("\n== engine exits by itself with code 0 ==")
    write_engine("polite")
    p = mod.Plugin()
    async with p._lock:
        await p._start_locked(p._load_settings())
    p._proc.terminate()  # same effect as `net-merge off` from a terminal
    await asyncio.sleep(0.8)
    st = p._build_status_response()
    record(
        "clean engine exit is not reported as an error",
        st["last_error"] is None and not st["active"],
        f"active={st['active']} last_error={st['last_error']!r}",
    )
    await p._unload()


async def scenario_error_messages() -> None:
    print("\n== error messages shown to the user ==")
    p = mod.Plugin()
    cases = {
        "error: no usable IPv4 adapters found (try: net-merge list)": "No usable network connection",
        "net-merge is already running (check the system tray, or run `net-merge off`).": "Another net-merge instance",
    }
    ok = True
    for raw, expect in cases.items():
        with open(mod.ENGINE_LOG_PATH, "w") as f:
            f.write(raw + "\n")
        got = p._read_last_log_error()
        ok = ok and expect in got and "try: net-merge list" not in got
    record("friendly engine errors", ok, "mapped both messages")


async def scenario_orphan() -> None:
    print("\n== orphaned engine from a previous (killed) plugin run ==")
    if not HAS_PROC:
        skip("orphan engine is stopped", "needs /proc")
        return
    write_engine("polite")
    p = mod.Plugin()
    orphan = subprocess.Popen(
        [ENGINE, "run", "-state-dir", RUNTIME, "-log", os.path.join(LOGS, "orphan.log")],
        start_new_session=True,
    )
    try:
        await asyncio.sleep(0.4)
        p._write_pid_file(orphan.pid)
        found = p._read_orphan_pids()
        stopped = await p._stop_orphan_engine(wait_timeout=2.0)
        await asyncio.sleep(0.2)
        gone = orphan.poll() is not None
        record(
            "orphan engine is stopped",
            found == [orphan.pid] and stopped and gone,
            f"found={found} stopped={stopped} gone={gone}",
        )
    finally:
        if orphan.poll() is None:
            orphan.kill()
        orphan.wait()


async def scenario_pid_reuse() -> None:
    print("\n== stale PID file pointing at an unrelated process ==")
    if not HAS_PROC:
        skip("PID reuse safety", "needs /proc")
        return
    p = mod.Plugin()
    bystander = subprocess.Popen(["sleep", "30"])
    decoy = subprocess.Popen(["bash", "-c", "sleep 30 # net-merge run", "net-merge"])
    try:
        results_found = []
        for victim in (bystander.pid, decoy.pid, os.getpid()):
            p._write_pid_file(victim)
            results_found.append(p._read_orphan_pids())
        await p._stop_orphan_engine(wait_timeout=0.3)
        survived = bystander.poll() is None and decoy.poll() is None
        record(
            "recycled PIDs are never signalled",
            all(r == [] for r in results_found) and survived,
            f"candidates={results_found} survived={survived}",
        )
    finally:
        for proc in (decoy, bystander):
            if proc.poll() is None:
                proc.kill()
            proc.wait()


async def main() -> None:
    await scenario("engine exits promptly on SIGTERM", "polite", 3.5)
    await scenario("engine ignores SIGTERM (worst case)", "ignore", 3.6)
    await scenario_race()
    await scenario_toggle()
    await scenario_clean_exit()
    await scenario_error_messages()
    await scenario_orphan()
    await scenario_pid_reuse()
    bad = [r for r in results if not r[1]]
    print(f"\nSUMMARY: {len(results) - len(bad)}/{len(results)} passed")
    sys.exit(1 if bad else 0)


asyncio.run(main())
