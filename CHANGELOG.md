# Changelog

## [1.0.4] - 2026-11-28

### Fixed
- Fix IPv6 status label mapping in `src/i18n.ts` where `Off` (`off (refused, apps use IPv4)`) was shown as `IPv4 fallback active` and `Auto` with full IPv6 (`auto: balanced`) fell back to static help text.
- Check route netmask (`00000000`) in `_has_ipv4_default_route()` so `/1` tunnel routes are not mistaken for a physical default route.
- Check `@net-merge` socket lock before truncating `net-merge.log` or spawning `net-merge run`, and avoid opening the log file twice in truncate mode.
- Separate monotonic `_unloading` state from `_stopping` so concurrent `update_setting()` or `reset_routes()` calls cannot restart `net-merge` after `_unload()` begins.
- Render zero-width load bar for offline or zero-weight adapters in `src/index.tsx`.

### Changed
- Move `net-merge.log` from `DECKY_PLUGIN_RUNTIME_DIR` to `DECKY_PLUGIN_LOG_DIR` to match Decky's log layout and documentation.
- Clarify Russian `Phone Cooling` description in `src/i18n.ts`.
- Remove unused template files (`.vscode/`, `flake.nix`, `flake.lock`, `.envrc`, `src/types.d.ts`) and unused `@types/webpack` dependency.
- Extract release notes from `CHANGELOG.md` in `.github/workflows/release.yml` and rewrite `README.md`.

## [1.0.3] - 2026-11-28

### Changed
- Bundle third-party license notices (`net-merge` MIT and `decky-plugin-template` BSD-3-Clause) inside `LICENSE` so they are included in Decky Store release archives.
- Update `@decky/ui` from `^4.11.0` to `^5.0.2`.

## [1.0.2] - 2026-11-28

### Changed
- Simplify `main.py`: consolidate file cleanup helpers, settings I/O, and `_unload()` lock handling without changing the frontend RPC contract.
- Refactor `src/index.tsx`: extract `AdapterCard` and `SpeedValue` components, move inline styles into a static style table, and drop redundant request-sequence tracking.

### Documentation
- Add `usbmuxd` and `ipheth` setup steps for iPhone USB tethering on SteamOS in `README.md`.

## [1.0.1] - 2026-11-28

### Fixed
- Enforce a 3.5s timeout in `_unload()` with a synchronous `SIGKILL` fallback so Decky Loader does not kill the plugin process before TUN cleanup completes.
- Match `/proc/<pid>/cmdline` against the plugin's `bin/net-merge` path and `run` subcommand before signaling saved PIDs, preventing false matches on recycled PIDs or standalone `net-merge` instances.
- Treat exit code `0` from `net-merge` as a clean stop instead of emitting a crash event.
- Map raw `no usable IPv4 adapters` and `already running` engine log errors to plain UI messages.

### Changed
- Remove legacy `~/.cache/net-merge` settings migration and `systemctl disable net-merge.service` calls from plugin startup.

### Added
- Process lifecycle test suite (`tests/lifecycle_harness.py`), CI workflow (`.github/workflows/ci.yml`), and bug report issue form.

## [1.0.0] - 2026-11-27

### Added
- Static Linux `x86_64` build of `net-merge` (`v0.4.0`, `CGO_ENABLED=0`) packaged via Docker/Make.
- Python backend (`main.py`) managing `net-merge run` and `net-merge cleanup`, atomic JSON config writes, orphan process recovery, and delayed boot auto-start (waits up to 45s for an IPv4 default route).
- Quick Access Menu UI (`@decky/ui`) with per-adapter throughput (`Mbit/s`), active flow counts, traffic share bars, Game Mode, Phone Cooling, IPv6 policy (`auto`, `off`, `on`), and manual route reset.
- English and Russian UI translations matching the SteamOS language setting.
- GitHub Actions workflow building `decky-net-merge.zip` on tag push.
