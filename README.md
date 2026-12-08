# USB Dashboard

<p align="center">
  <img src="https://img.shields.io/badge/GTK-4-4A86CF?logo=gtk&logoColor=white" alt="GTK 4" />
  <img src="https://img.shields.io/badge/Libadwaita-1.x-3584E4" alt="Libadwaita" />
  <img src="https://img.shields.io/badge/Linux-Wayland%20%2F%20X11-FCC624?logo=linux&logoColor=black" alt="Linux Wayland and X11" />
  <img src="https://img.shields.io/badge/RAM-~30%20MB-3F7F5F" alt="About 30 MB RAM" />
  <a href="./LICENSE"><img src="./assets/icons/com.joaopster.UsbDashboard.svg" width="18" alt="USB Dashboard icon" /></a>
</p>

<p align="center">
  A native GTK 4 and Libadwaita HUD built for a tiny 70mm x 50mm (960x640) secondary desk monitor on Linux. It shows CPU, RAM, GPU, temperatures, Claude and Antigravity AI quotas, Linear tasks, WakaTime coding hours, and Sentry issues in a retro Macintosh System 6/7 frame.
</p>

<p align="center">
  <img src="./docs/screenshots/main.png" width="49%" alt="Main HUD in day mode showing CPU, RAM, GPU, temperatures, and Antigravity quota" />
  <img src="./docs/screenshots/night-dual.png" width="49%" alt="Main HUD in night mode showing Claude and Antigravity quotas side by side" />
</p>

<p align="center">
  <img src="./docs/screenshots/linear.png" width="32%" alt="Linear tasks page with priority bars and right-aligned status badges" />
  <img src="./docs/screenshots/wakatime.png" width="32%" alt="WakaTime page showing coding time today, last 7 days, and top projects" />
  <img src="./docs/screenshots/sentry.png" width="32%" alt="Sentry page with issue counts and severity badges" />
</p>

## Why I rewrote it in GTK 4

The first version of this project ran on Electron and LibreHardwareMonitor on Windows. When I moved my workstation to Linux, keeping a whole Chromium process alive just to draw five cards on a 3.4 inch screen felt wasteful. The v2.0 rewrite drops Electron completely and talks directly to GTK 4, Cairo, `/proc`, `/sys/class/hwmon`, and `nvidia-smi`.

Memory usage sits around 30 MB with zero VRAM overhead, and startup takes less than a second. Because the physical panel is only 70mm x 50mm (roughly 13.7 logical pixels per millimeter at 960x640), every font size, border width, and color contrast pair is tuned to be readable from 60 cm away without squinting.

What you get in v2.0:

- Native fullscreen kiosk binding on your secondary display (such as `HDMI-1`), hidden from the GNOME Dock and Alt+Tab via EWMH `SKIP_TASKBAR`, `SKIP_PAGER`, and `STICKY` hints.
- Retro Macintosh System 6/7 chrome with 3px ink frames, 4px hard drop shadows, titlebar pinstripes, icon badges, and a warm obsidian night theme (see [DESIGN.md](./DESIGN.md)).
- Smooth 60fps Cairo VU-meter bars with recessed empty cells, peak-hold decay markers on CPU/RAM/GPU, segmented thermal gauges, and animated page transitions.
- Live AI quota tracking for Antigravity (`agy`), Claude (OAuth API or local cache), or both side by side.
- Direct Linux hardware telemetry from `/proc/stat`, `/proc/meminfo`, `hwmon` (`k10temp`, `coretemp`, `nvme`), and `nvidia-smi` or `amdgpu` sysfs.
- A retro-modern Quick Setup screen in GTK 4 and Libadwaita with English, Portuguese, and Spanish support, plus a JSON CLI so humans and AI coding agents can configure and reload the HUD without editing files by hand.

## Quick Setup and Settings

Opening `usb-dashboard-settings` (or pressing `S` inside the HUD) lands straight on the Quick Setup tab in the same Macintosh System 6/7 visual style as the HUD. One click on **Auto-Configure All** scans your secondary monitor, temperature sensors, Antigravity and Claude sessions, Sentry CLI organizations, Linear, and WakaTime, then writes `~/.config/usb-dashboard/config.json` with `0600` permissions and hot-reloads the running HUD.

<p align="center">
  <img src="./docs/screenshots/setup.png" width="78%" alt="Retro-modern Quick Setup window showing one-click auto-configure, language, theme, AI provider, page toggles, and inline service cards" />
</p>

You can switch Language (English by default, plus Portuguese and Spanish), change Day/Night/Auto themes, pick your AI provider, toggle which pages rotate, or expand Sentry, Linear, and WakaTime (OAuth2 loopback flow) inline without hunting through extra tabs.

## Installation

### Linux (Debian, Ubuntu, Pop!_OS) via GitHub Releases

Download the latest `.deb` package from [GitHub Releases](https://github.com/J-Pster/usb-dashboard/releases) and install it with `apt` so all GTK 4 and Libadwaita runtime packages are pulled in automatically:

```bash
curl -LO https://github.com/J-Pster/usb-dashboard/releases/latest/download/usb-dashboard_2.0.0_all.deb
sudo apt install ./usb-dashboard_2.0.0_all.deb
systemctl --user enable --now usb-dashboard.service
```

### Linux (Fedora, Arch, and other distros) via Release Tarball

Download the portable `.tar.gz` bundle from [GitHub Releases](https://github.com/J-Pster/usb-dashboard/releases) and run the bundled installer:

```bash
curl -LO https://github.com/J-Pster/usb-dashboard/releases/latest/download/usb-dashboard-2.0.0-linux.tar.gz
tar -xzf usb-dashboard-2.0.0-linux.tar.gz
cd usb-dashboard-2.0.0-linux
./install.sh --with-deps --start
```

### Linux from source

```bash
git clone https://github.com/J-Pster/usb-dashboard.git
cd usb-dashboard
./install.sh --with-deps --start
```

Installer flags:

| Flag | Behavior |
| --- | --- |
| `--with-deps` | Installs `python3-gi`, `python3-gi-cairo`, GTK 4, Libadwaita, `librsvg`, and `fontconfig` (Debian/Ubuntu, Fedora, Arch) |
| `--link` | Developer mode that symlinks `~/.local/share/usb-dashboard-app` to your git checkout |
| `--no-autostart` | Installs the `systemd --user` unit without enabling it at login |
| `--start` | Starts or restarts `usb-dashboard.service` right after installation |

To uninstall:

```bash
./uninstall.sh          # keeps ~/.config/usb-dashboard/config.json
./uninstall.sh --purge  # removes config as well
```

### Windows (Legacy v1.x Electron edition)

Version 2.0 is a Linux-native GTK 4 port and does not run directly on Windows. If you are on Windows and want the original Electron dashboard powered by LibreHardwareMonitor, check out the last v1.x commit (`2c67b45`):

```powershell
git clone https://github.com/J-Pster/usb-dashboard.git
cd usb-dashboard
git checkout 2c67b45
npm install
npm start
```

You need [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases) running with its Remote Web Server enabled on port `8085` for CPU, GPU, and temperature readings on Windows.

## CLI and AI Agent Control

Every setting and live HUD action is exposed over the CLI with clean JSON output, so you (or an AI agent like Antigravity, Claude Code, or Codex) can inspect and configure the display from a terminal. Secrets are always masked in `--config-get`.

| Command | Action |
| --- | --- |
| `usb-dashboard` | Launches the HUD fullscreen on the secondary monitor (falls back to a window if unplugged) |
| `usb-dashboard --windowed` | Opens the HUD in a resizable window on the primary monitor |
| `usb-dashboard --monitor HDMI-1` | Forces a specific GDK connector |
| `usb-dashboard-settings` | Opens the Libadwaita Quick Setup and Settings window |
| `usb-dashboard --auto-setup` | Auto-detects monitor, sensors, and logged-in integrations, saves config, reloads HUD, prints JSON |
| `usb-dashboard --config-get` | Prints current config as redacted JSON |
| `usb-dashboard --config-set KEY=VALUE` | Updates one or more dot-path keys (such as `theme.mode=night ai.provider=both`) and reloads HUD |
| `usb-dashboard --reset-config` | Resets config to defaults and reloads HUD |
| `usb-dashboard --doctor` | Inspects live sensors, monitors, integrations, config, and running HUD status |
| `usb-dashboard --status` | Prints JSON status of the running HUD via Unix socket IPC |
| `usb-dashboard --reload` | Live-reloads configuration on the running HUD |
| `usb-dashboard --next` / `--prev` / `--pause` | Remote-controls page rotation from CLI or desktop hotkeys |

### Keyboard shortcuts inside the HUD

| Key | Action |
| --- | --- |
| `Space` | Pause or resume automatic page rotation |
| `Left` / `Right` | Previous or next page |
| `Up` / `Down` | Smooth-scroll the Linear task list |
| `S` or `Ctrl+,` (or double-click `SYSTEM HUD`) | Open the Settings window |
| `F5` or `Ctrl+R` | Reload config and force collector refresh |
| `Esc` or `Ctrl+Q` | Quit the HUD |

## Service and Logs

On Linux, the HUD runs as a user service under `systemd --user`:

```bash
systemctl --user status usb-dashboard
systemctl --user restart usb-dashboard
journalctl --user -u usb-dashboard -f
```

## Building Releases and Running Tests

Run the test suite locally:

```bash
python3 -m unittest discover -s tests -v
```

Build the Linux `.deb` package, portable `.tar.gz`, and `SHA256SUMS.txt` locally:

```bash
./scripts/build-release.sh
```

Pushing a version tag (such as `git tag v2.0.0 && git push origin v2.0.0`) triggers [release.yml](./.github/workflows/release.yml), which runs the test suite, builds both Linux artifacts, generates checksums, and publishes the GitHub Release automatically.

## License

[PolyForm Noncommercial 1.0.0](./LICENSE)
