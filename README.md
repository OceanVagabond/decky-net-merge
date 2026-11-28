# Net-Merge for Decky Loader

[![CI](https://github.com/OceanVagabond/decky-net-merge/actions/workflows/ci.yml/badge.svg)](https://github.com/OceanVagabond/decky-net-merge/actions/workflows/ci.yml)

Decky Loader plugin wrapping [net-merge](https://github.com/net-merge/net-merge) to split multi-connection traffic across Wi-Fi, USB phone tethering, and docked Ethernet on SteamOS without a VPN or remote proxy.

![Net-Merge panel in the SteamOS Quick Access Menu](assets/screenshot.png)

## How It Works

Each new outbound socket is bound to one of the active network interfaces weighted by measured throughput. Multi-connection workloads (Steam downloads, OS updates, multi-stream HTTP/torrent transfers) run across all connected links in parallel. A single TCP connection always stays on one interface.

Measured on Steam Deck (SteamOS 3.9.5, Decky Loader v3.3.1): the static Go daemon used ~27 MB RSS and ~0.4% CPU during a 100 MB download at ~9.4 MB/s over the local TUN device.

## Install

Requires [Decky Loader](https://decky.xyz) on SteamOS.

### Install from URL

1. Open `... -> Decky -> Settings -> General` and enable **Developer Mode**.
2. Open `Developer -> Install Plugin from URL` and paste:
   ```text
   https://github.com/OceanVagabond/decky-net-merge/releases/latest/download/decky-net-merge.zip
   ```
3. Select **Install**.

### Install from ZIP

Download `decky-net-merge.zip` from [Releases](https://github.com/OceanVagabond/decky-net-merge/releases/latest), then open `... -> Decky -> Settings -> Developer -> Install Plugin from ZIP`.

## Features

- Per-adapter download/upload rates (`Mbit/s`), active flow counts, and load split bars in the Quick Access Menu.
- **Game Mode:** keeps bulk TCP transfers off interfaces carrying interactive game or voice UDP traffic.
- **Phone Cooling:** throttles sustained heavy load on tethered phones to reduce heat and battery drain.
- **IPv6 Policy (`Auto` / `Off` / `On`):** `Auto` falls back to IPv4 when any active link lacks IPv6 so traffic stays split across all adapters.
- **Auto-start on boot:** waits up to 45s after boot for an IPv4 default route before starting `net-merge`.
- English and Russian UI (selected from the SteamOS locale).

## Root Permission (`flags: ["root"]`)

`net-merge` creates a local TUN device (`/dev/net/tun`), installs `/1` policy routes via Linux `netlink` (`CAP_NET_ADMIN`), and binds outbound sockets to physical interfaces (`SO_BINDTOIFINDEX`).

- All subprocesses are spawned with `asyncio.create_subprocess_exec` (no `shell=True` or external shell scripts).
- Config, runtime state, and logs stay inside `DECKY_PLUGIN_SETTINGS_DIR`, `DECKY_PLUGIN_RUNTIME_DIR`, and `DECKY_PLUGIN_LOG_DIR`.
- Disabling the toggle or unloading the plugin stops `net-merge` and removes the TUN interface and routes.

## Usage

1. Connect the Steam Deck to two or more networks (for example Wi-Fi + USB tethering, or docked Ethernet + Wi-Fi).
2. Open `... -> Decky -> Net-Merge`.
3. Enable **Net-Merge**.

### iPhone USB Tethering

Android USB tethering and Ethernet adapters work out of the box on SteamOS. iPhone USB tethering requires the `usbmuxd` daemon (the `ipheth` kernel module is already included in SteamOS). This plugin does not modify the read-only root partition or install system packages.

<details>
<summary>Enabling usbmuxd for iPhone USB tethering on SteamOS</summary>

Run once in Desktop Mode (`Konsole`) or over SSH:

1. Load `ipheth` and enable `usbmuxd` (if already present on your SteamOS image):
   ```bash
   sudo modprobe ipheth
   sudo systemctl enable --now usbmuxd
   ```
2. If `usbmuxd.service` is missing, install `usbmuxd` from the SteamOS repositories:
   ```bash
   sudo steamos-readonly disable
   sudo pacman-key --init
   sudo pacman-key --populate archlinux holo
   sudo pacman -Sy --noconfirm usbmuxd
   sudo systemctl enable --now usbmuxd
   sudo steamos-readonly enable
   ```
3. Unlock the iPhone, connect it via USB, tap **Trust This Computer**, then toggle **Settings -> Personal Hotspot -> Allow Others to Join** off and back on.

Note: major SteamOS image updates replace the root filesystem, so `usbmuxd` may need to be re-enabled after an OS upgrade.

</details>

## Troubleshooting

- **Status shows `Standby` (1 link):** `net-merge` is running, but only one usable link is connected. Connect a second network to split traffic.
- **iPhone tether does not show up:** confirm `usbmuxd` is active and the phone accepted **Trust This Computer** (see [iPhone USB Tethering](#iphone-usb-tethering)).
- **No usable network connection found:** no physical interface has an IPv4 address yet. Connect to Wi-Fi, Ethernet, or a tether and enable the toggle again.
- **Another net-merge instance is already running:** a standalone `net-merge` process already holds the `@net-merge` abstract socket. Stop it before enabling the plugin.
- **Connectivity stalls after an unclean shutdown:** use **Reset Network Routes** in the plugin settings, or run:
  ```bash
  sudo /home/deck/homebrew/plugins/decky-net-merge/bin/net-merge cleanup
  ```

Logs are written to `/home/deck/homebrew/logs/decky-net-merge/` (`net-merge.log` and Decky's `plugin.log`). Attach the tail of those files when filing a [bug report](https://github.com/OceanVagabond/decky-net-merge/issues/new?template=bug_report.yml).

## Build from Source

Prerequisites: Node.js 20+, `pnpm` 9, and Go 1.27+ (or Docker).

```bash
git clone --recurse-submodules https://github.com/OceanVagabond/decky-net-merge.git
cd decky-net-merge

# Frontend bundle + typecheck
pnpm install
pnpm run test
pnpm run build

# Static Linux x86_64 backend binary (local Go toolchain)
make -C backend all

# Or build backend inside Docker (matching decky-cli)
docker build -t decky-net-merge-backend ./backend
docker run --rm --user "$(id -u):$(id -g)" -v "$(pwd)/backend:/backend" decky-net-merge-backend
```

The compiled binary is written to `backend/out/net-merge` and packaged into `bin/net-merge` by `decky plugin build`.

## License

- Plugin code: MIT License, Copyright (c) 2026 OceanVagabond. See [LICENSE](LICENSE).
- Third-party components: [net-merge](https://github.com/net-merge/net-merge) by Rohit Mahto (MIT) and `decky-plugin-template` by Steam Deck Homebrew (BSD-3-Clause). See [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
