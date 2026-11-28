# Net-Merge for Decky Loader

Combine multiple internet connections simultaneously on your Steam Deck — such as **Wi-Fi + USB Phone Tethering + Docked Ethernet** — right from the SteamOS Quick Access Menu.

Powered by [net-merge](https://github.com/net-merge/net-merge), a local per-connection multi-link load balancer with **no external VPNs, proxies, or servers required**.

![Net-Merge Screenshot](assets/screenshot.png)

## Features

- **Multi-Link Load Balancing:** Distribute parallel downloads (Steam game downloads, updates, browsers) across all active interfaces at once.
- **Live Adapter Telemetry:** Monitor combined and per-adapter download/upload throughput (`Mbit/s`), active flow counts, link health, and USB tether cooling state in real time.
- **Game Mode:** Keeps heavy background TCP transfers off the link currently carrying low-latency UDP game or voice packets.
- **Phone Cooling:** Automatically throttles sustained heavy traffic over mobile hotspots/USB tethers to prevent phone overheating and battery drain.
- **Smart IPv6 Policy:** `Auto` mode falls back to IPv4 when not every active adapter supports IPv6, ensuring traffic balances across all links instead of pinning to a single IPv6 interface.
- **Auto-start & Safe Teardown:** Optional boot auto-start and automatic virtual TUN route cleanup on stop, crash, or plugin unload.
- **Bilingual UI:** English and Russian localization out of the box (automatically follows SteamOS language).

## Installation

Requires [Decky Loader](https://decky.xyz) on SteamOS. Tested with Decky Loader v3.3.1 on SteamOS 3.9.5.

### Option 1: Install from URL (recommended)

No terminal, Desktop Mode, or SSH required:

1. Open `•••` → **Decky** → **Settings** → **General** and enable **Developer Mode**.
2. Open the **Developer** tab and select **Install Plugin from URL**.
3. Paste the direct link to the latest release:
   ```text
   https://github.com/OceanVagabond/decky-net-merge/releases/latest/download/decky-net-merge.zip
   ```
4. Click **Install**.

### Option 2: Install from ZIP

Download `decky-net-merge.zip` from the [latest release](https://github.com/OceanVagabond/decky-net-merge/releases/latest), then open `•••` → **Decky** → **Settings** → **Developer** → **Install Plugin from ZIP**.

## Why Root Permission (`flags: ["root"]`) Is Required

`net-merge` operates at the OS network layer by creating a local virtual kernel TUN interface (`/dev/net/tun`), assigning capturing `/1` routes via Linux `netlink` (`CAP_NET_ADMIN`), and pinning outbound sockets to physical interfaces (`SO_BINDTOIFINDEX`).

- No user shell commands (`shell=True`) or remote scripts are executed.
- All configuration and runtime state stay strictly inside Decky's `DECKY_PLUGIN_SETTINGS_DIR`, `DECKY_PLUGIN_RUNTIME_DIR`, and `DECKY_PLUGIN_LOG_DIR`.
- Stopping the toggle or unloading/uninstalling the plugin cleanly removes the TUN interface and restores standard SteamOS routing.

## Usage

1. Connect your Steam Deck to two or more networks, for example **Wi-Fi** plus **USB tethering** from a phone, or **docked Ethernet** plus **Wi-Fi**.
2. Open the Quick Access Menu (`•••`) → **Decky** → **Net-Merge**.
3. Enable **Net-Merge**. Parallel multi-connection traffic (such as Steam downloads) is spread across all active links automatically.

### iPhone USB Tethering (SteamOS Setup)

**Android USB tethering** and **Ethernet** (dock or USB-LAN) work out of the box on SteamOS. **iPhone USB tethering** requires the `usbmuxd` daemon to be running (the `ipheth` kernel driver is already built into SteamOS). Net-Merge intentionally does not modify the read-only SteamOS system partition or install system packages automatically.

Run the steps below once in **Desktop Mode → Konsole** (or over SSH):

1. **Enable `usbmuxd` and load `ipheth`** (if `usbmuxd` is already installed on your SteamOS build, e.g. SteamOS 3.9.5):
   ```bash
   sudo modprobe ipheth
   sudo systemctl enable --now usbmuxd
   ```
2. **If you get `Unit usbmuxd.service does not exist`**, install `usbmuxd` from the SteamOS repositories:
   ```bash
   sudo steamos-readonly disable
   sudo pacman-key --init
   sudo pacman-key --populate archlinux holo
   sudo pacman -Sy --noconfirm usbmuxd
   sudo systemctl enable --now usbmuxd
   sudo steamos-readonly enable
   ```
3. **On your iPhone:** unlock the phone, plug it into the Steam Deck via USB, tap **Trust This Computer**, then go to **Settings → Personal Hotspot** and toggle **Allow Others to Join** off and back on (if prompted, choose **USB Only**).

> **Note:** Major SteamOS updates overwrite the root filesystem, so you may need to reinstall `usbmuxd` after an OS upgrade. Once `usbmuxd` is installed and enabled, `ipheth` normally loads automatically when the iPhone is plugged in; if it does not appear after a reboot, run `sudo modprobe ipheth`.

## Troubleshooting

| What you see | What it means / what to do |
| --- | --- |
| **Standby**, 1 link | Net-Merge is running but only one connection is available. Connect a second one to combine speeds. |
| iPhone USB tether does not appear | iOS requires `usbmuxd` and pairing. Follow [iPhone USB Tethering](#iphone-usb-tethering-steamos-setup). |
| *No usable network connection found* | No Wi-Fi, Ethernet, or tether with an IPv4 address yet. Connect, then switch Net-Merge on again. With **Auto-start** enabled, Net-Merge waits up to 45 s after boot for the network. |
| *Another net-merge instance is already running* | A standalone `net-merge` (tray or service) holds the single-instance lock. Stop it first. |
| Network feels stuck after a crash | Tap **Reset Network Routes**. From Konsole: `sudo /home/deck/homebrew/plugins/decky-net-merge/bin/net-merge cleanup`. |

Logs for bug reports: `/home/deck/homebrew/data/decky-net-merge/net-merge.log` (engine, overwritten on each start) and `/home/deck/homebrew/logs/decky-net-merge/` (plugin). The [bug report form](https://github.com/OceanVagabond/decky-net-merge/issues/new?template=bug_report.yml) asks for exactly these.

## Building from Source

### Prerequisites

- Node.js 18+ and `pnpm` v9 (`npm i -g pnpm@9`)
- Docker (used by `decky-cli` to compile the static Linux `x86_64` Go binary in `backend/`)

### Clone & Build

```bash
git clone --recurse-submodules https://github.com/OceanVagabond/decky-net-merge.git
cd decky-net-merge

# Frontend bundle
pnpm install
pnpm run build

# Backend binary (via Decky CLI or Docker)
docker build -t decky-net-merge-backend ./backend
docker run --rm -v "$(pwd)/backend:/backend" decky-net-merge-backend
```

The compiled static binary is placed in `backend/out/net-merge` and packaged into `bin/net-merge` by `decky plugin build`.

## Credits & License

- Plugin code: **MIT License** (Copyright © 2026 [@OceanVagabond](https://github.com/OceanVagabond)). See [LICENSE](LICENSE).
- Bundled engine & template: **[net-merge](https://github.com/net-merge/net-merge)** by Rohit Mahto (MIT) and `decky-plugin-template` by Steam Deck Homebrew (BSD-3-Clause). See [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
