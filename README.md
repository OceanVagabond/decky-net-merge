<h1 align="center">Net-Merge for Decky Loader</h1>

<p align="center">
  <strong>Use all your internet connections at once on Steam Deck.</strong><br>
  Combine Wi-Fi, USB phone tethering, and docked Ethernet from the Quick Access Menu without VPNs or proxy servers.
</p>

<p align="center">
  <a href="#install">Install</a> ·
  <a href="#features">Features</a> ·
  <a href="#usage">Usage</a> ·
  <a href="#iphone-setup">iPhone Setup</a> ·
  <a href="#troubleshooting">Troubleshooting</a> ·
  <a href="#build">Build</a>
</p>

<p align="center">
  <a href="https://github.com/OceanVagabond/decky-net-merge/actions/workflows/ci.yml"><img src="https://github.com/OceanVagabond/decky-net-merge/actions/workflows/ci.yml/badge.svg" height="20" alt="CI"></a>
  <a href="https://github.com/OceanVagabond/decky-net-merge/releases"><img src="https://img.shields.io/github/v/release/OceanVagabond/decky-net-merge" height="20" alt="Latest release"></a>
  <a href="https://github.com/OceanVagabond/decky-net-merge/releases"><img src="https://img.shields.io/github/downloads/OceanVagabond/decky-net-merge/total" height="20" alt="Downloads"></a>
  <a href="https://github.com/OceanVagabond/decky-net-merge/blob/main/LICENSE"><img src="https://img.shields.io/github/license/OceanVagabond/decky-net-merge" height="20" alt="License"></a>
  <img src="https://img.shields.io/badge/SteamOS-Decky%20Loader-1a9fff?logo=steamdeck&logoColor=white" height="20" alt="SteamOS Decky Loader">
</p>

<p align="center">
  <img src="assets/screenshot.png" width="420" alt="Net-Merge running in the SteamOS Quick Access Menu with Wi-Fi and USB tethering active">
  <br>
  <sub>Built on <a href="https://github.com/net-merge/net-merge">net-merge</a>. Follows your SteamOS language (EN / RU).</sub>
</p>

Tested on **Steam Deck (SteamOS 3.9.5, Decky Loader v3.3.1)**: under a 100 MB download test the Go engine held around **27 MB RAM** and **0.4% CPU**, matching native `wlan0` speed (~9.4 MB/s through the local TUN vs ~9.3 MB/s direct).

- **Good for:** Steam game downloads, OS updates, multi-connection browser downloads, cloud sync, torrents.
- **Not for:** single-connection transfers. One TCP stream always stays on one interface.

## Install

Requires [Decky Loader](https://decky.xyz) on SteamOS.

### Option 1: Install from URL (recommended)

No terminal, Desktop Mode, or SSH needed:

1. Open `•••` → **Decky** → **Settings** → **General** and turn on **Developer Mode**.
2. Open the **Developer** tab and select **Install Plugin from URL**.
3. Paste the latest release URL:
   ```text
   https://github.com/OceanVagabond/decky-net-merge/releases/latest/download/decky-net-merge.zip
   ```
4. Click **Install**.

### Option 2: Install from ZIP

Download `decky-net-merge.zip` from the [latest release](https://github.com/OceanVagabond/decky-net-merge/releases/latest), then open `•••` → **Decky** → **Settings** → **Developer** → **Install Plugin from ZIP**.

## Features

Every new outbound connection is assigned to one of your active links, weighted by measured speed. When Steam or a browser opens multiple connections, they run across Wi-Fi, USB tethering, and Ethernet in parallel.

- Live per-adapter download/upload speeds (`Mbit/s`), active flow counts, and load split bar inside the Quick Access Menu.
- **Game Mode** keeps heavy background TCP transfers off whichever link is carrying game or voice UDP traffic.
- **Phone Cooling** caps sustained heavy load on a phone tether so your phone doesn't overheat or drain as fast.
- **IPv6 Auto mode** drops back to IPv4 if one of your links lacks IPv6, instead of funneling everything over a single IPv6 interface.
- Optional boot auto-start (waits up to 45 s for Wi-Fi/DHCP after power-on instead of failing immediately).
- English and Russian UI, chosen automatically from SteamOS language settings.

## Why Root Permission (`flags: ["root"]`) Is Required

`net-merge` creates a local virtual TUN interface (`/dev/net/tun`), adds `/1` capture routes over Linux `netlink` (`CAP_NET_ADMIN`), and binds outbound sockets to physical interfaces (`SO_BINDTOIFINDEX`).

- No user shell commands (`shell=True`) or remote scripts are run.
- Settings, runtime files, and logs stay inside Decky's `DECKY_PLUGIN_SETTINGS_DIR`, `DECKY_PLUGIN_RUNTIME_DIR`, and `DECKY_PLUGIN_LOG_DIR`.
- Turning the toggle off or unloading the plugin tears down the TUN interface and restores normal SteamOS routes.

## Usage

1. Connect your Steam Deck to two or more networks (for example Wi-Fi + USB tethering, or docked Ethernet + Wi-Fi).
2. Open `•••` → **Decky** → **Net-Merge**.
3. Turn **Net-Merge** on.

### iPhone Setup

**Android USB tethering** and **Ethernet** (dock or USB-LAN) work out of the box on SteamOS. **iPhone USB tethering** needs the `usbmuxd` daemon running (the `ipheth` kernel driver is already built into SteamOS). Net-Merge does not touch the read-only SteamOS system partition or install system packages for you.

<details>
<summary><strong>Step-by-step iPhone USB tethering setup for SteamOS</strong></summary>
<br>

Run these commands once in **Desktop Mode → Konsole** (or over SSH):

1. **Enable `usbmuxd` and load `ipheth`** (if `usbmuxd` is already installed on your SteamOS build):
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

</details>

## Troubleshooting

<details>
<summary><strong>Status shows Standby (1 link)</strong></summary>

Net-Merge is running, but only one link is up right now. Plug in or connect a second network to combine speeds.

</details>

<details>
<summary><strong>iPhone USB tether does not appear</strong></summary>

iOS tethering needs `usbmuxd` and device pairing (**Trust This Computer**). Follow the [iPhone Setup](#iphone-setup) steps above. Android tethering and Ethernet don't need any extra setup.

</details>

<details>
<summary><strong>No usable network connection found</strong></summary>

None of your adapters have an IPv4 address yet. Connect to Wi-Fi, Ethernet, or a tether and switch **Net-Merge** back on. With **Auto-start on boot** enabled, the plugin waits up to 45 s for a network route before giving up.

</details>

<details>
<summary><strong>Another net-merge instance is already running</strong></summary>

A standalone `net-merge` process (CLI or tray) already holds the `@net-merge` socket. Stop that process first, then turn the plugin on.

</details>

<details>
<summary><strong>Network feels stuck after a crash</strong></summary>

Tap **Reset Network Routes** at the bottom of the plugin panel, or run in Konsole:

```bash
sudo /home/deck/homebrew/plugins/decky-net-merge/bin/net-merge cleanup
```

</details>

Logs: `/home/deck/homebrew/data/decky-net-merge/net-merge.log` (engine) and `/home/deck/homebrew/logs/decky-net-merge/` (plugin). Please include them if you open a [bug report](https://github.com/OceanVagabond/decky-net-merge/issues/new?template=bug_report.yml).

## Build

<details>
<summary><strong>Build from source (Node.js / pnpm + Docker)</strong></summary>
<br>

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

# Backend static binary (via Decky CLI or Docker)
docker build -t decky-net-merge-backend ./backend
docker run --rm -v "$(pwd)/backend:/backend" decky-net-merge-backend
```

The compiled static binary is placed in `backend/out/net-merge` and packaged into `bin/net-merge` by `decky plugin build`.

</details>

## Credits & License

- Plugin code: **MIT License** (Copyright © 2026 [@OceanVagabond](https://github.com/OceanVagabond)). See [LICENSE](LICENSE).
- Bundled engine & template: **[net-merge](https://github.com/net-merge/net-merge)** by Rohit Mahto (MIT) and `decky-plugin-template` by Steam Deck Homebrew (BSD-3-Clause). See [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
