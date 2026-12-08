#!/usr/bin/env bash
# Installer for USB Dashboard (Native Linux GTK 4 / Libadwaita)
# Supports Ubuntu/Debian, Fedora, and Arch Linux.
#
# Usage:
#   ./install.sh                  # Install to ~/.local + enable systemd user autostart
#   ./install.sh --with-deps      # Also install GTK 4 / Libadwaita / PyGObject deps via sudo
#   ./install.sh --link           # Symlink app directly to this git checkout (dev mode)
#   ./install.sh --no-autostart   # Install unit without enabling autostart
#   ./install.sh --start          # Immediately start/restart the HUD service after install

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DEST="$HOME/.local/share/usb-dashboard-app"
BIN_DIR="$HOME/.local/bin"
FONT_DIR="$HOME/.local/share/fonts/usb-dashboard"
ICON_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"
DESKTOP_DIR="$HOME/.local/share/applications"
SYSTEMD_DIR="$HOME/.config/systemd/user"

WITH_DEPS=0
DEV_LINK=0
ENABLE_AUTOSTART=1
START_NOW=0

for arg in "$@"; do
  case "$arg" in
    --with-deps)    WITH_DEPS=1 ;;
    --link)         DEV_LINK=1 ;;
    --no-autostart) ENABLE_AUTOSTART=0 ;;
    --start)        START_NOW=1 ;;
    -h|--help)
      cat <<'EOF'
Usage: ./install.sh [OPTIONS]

Options:
  --with-deps     Install GTK 4, Libadwaita, PyGObject and Cairo system packages via sudo
  --link          Symlink directly to this git checkout (developer mode)
  --no-autostart  Install systemd user service without enabling auto-start on login
  --start         Start (or restart) usb-dashboard.service immediately after install
  -h, --help      Show this help
EOF
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 1
      ;;
  esac
done

install_system_deps() {
  echo "==> Installing GTK 4, Libadwaita, PyGObject & Cairo dependencies..."
  if command -v apt-get >/dev/null 2>&1; then
    sudo apt-get update -qq
    sudo apt-get install -y \
      python3 python3-gi python3-gi-cairo \
      gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-gdkpixbuf-2.0 \
      librsvg2-common fontconfig
  elif command -v dnf >/dev/null 2>&1; then
    sudo dnf install -y \
      python3 python3-gobject python3-cairo \
      gtk4 libadwaita librsvg2 fontconfig
  elif command -v pacman >/dev/null 2>&1; then
    sudo pacman -Sy --needed --noconfirm \
      python python-gobject python-cairo \
      gtk4 libadwaita librsvg fontconfig
  else
    echo "Unsupported package manager. Install python3-gi, python3-cairo, gtk4, libadwaita and librsvg manually." >&2
    exit 1
  fi
}

check_runtime_deps() {
  if ! /usr/bin/python3 -c "import cairo, gi; gi.require_version('Gtk', '4.0'); gi.require_version('Adw', '1'); from gi.repository import Gtk, Adw" 2>/dev/null; then
    echo "Missing Python GTK 4 / Libadwaita / Cairo runtime bindings." >&2
    echo "Re-run with: ./install.sh --with-deps" >&2
    exit 1
  fi
}

if [[ "$WITH_DEPS" -eq 1 ]]; then
  install_system_deps
fi
check_runtime_deps

mkdir -p "$BIN_DIR" "$FONT_DIR" "$ICON_DIR" "$DESKTOP_DIR" "$SYSTEMD_DIR"

echo "==> Installing application files to $APP_DEST..."
rm -rf "$APP_DEST"
if [[ "$DEV_LINK" -eq 1 ]]; then
  ln -s "$SCRIPT_DIR" "$APP_DEST"
else
  mkdir -p "$APP_DEST"
  cp -a "$SCRIPT_DIR/usb_dashboard" "$APP_DEST/"
  cp -a "$SCRIPT_DIR/assets" "$APP_DEST/"
fi

echo "==> Installing bundled Space Grotesk fonts to $FONT_DIR..."
cp -a "$SCRIPT_DIR/assets/fonts/"*.ttf "$FONT_DIR/"
cp -a "$SCRIPT_DIR/assets/fonts/OFL.txt" "$FONT_DIR/"
if command -v fc-cache >/dev/null 2>&1; then
  fc-cache -f "$FONT_DIR" >/dev/null 2>&1 || true
fi

echo "==> Installing launchers to $BIN_DIR..."
install -m 0755 "$SCRIPT_DIR/bin/usb-dashboard" "$BIN_DIR/usb-dashboard"
install -m 0755 "$SCRIPT_DIR/bin/usb-dashboard-settings" "$BIN_DIR/usb-dashboard-settings"

echo "==> Installing icons and .desktop entries..."
# Clean up legacy filenames from earlier versions so no duplicate launchers remain
rm -f "$ICON_DIR/usb-dashboard.svg" \
      "$DESKTOP_DIR/usb-dashboard.desktop" \
      "$DESKTOP_DIR/usb-dashboard-settings.desktop"

install -m 0644 "$SCRIPT_DIR/assets/icons/com.joaopster.UsbDashboard.svg" "$ICON_DIR/com.joaopster.UsbDashboard.svg"
install -m 0644 "$SCRIPT_DIR/assets/icons/com.joaopster.UsbDashboardSettings.svg" "$ICON_DIR/com.joaopster.UsbDashboardSettings.svg"
sed "s|^Exec=usb-dashboard$|Exec=$BIN_DIR/usb-dashboard|; s|^Exec=usb-dashboard --windowed$|Exec=$BIN_DIR/usb-dashboard --windowed|; s|^Exec=usb-dashboard-settings$|Exec=$BIN_DIR/usb-dashboard-settings|" \
  "$SCRIPT_DIR/desktop/com.joaopster.UsbDashboard.desktop" > "$DESKTOP_DIR/com.joaopster.UsbDashboard.desktop"
sed "s|^Exec=usb-dashboard-settings$|Exec=$BIN_DIR/usb-dashboard-settings|; s|^Exec=usb-dashboard$|Exec=$BIN_DIR/usb-dashboard|" \
  "$SCRIPT_DIR/desktop/com.joaopster.UsbDashboardSettings.desktop" > "$DESKTOP_DIR/com.joaopster.UsbDashboardSettings.desktop"

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$DESKTOP_DIR" >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true
fi

echo "==> Installing systemd user service..."
install -m 0644 "$SCRIPT_DIR/systemd/usb-dashboard.service" "$SYSTEMD_DIR/usb-dashboard.service"
if command -v systemctl >/dev/null 2>&1; then
  systemctl --user daemon-reload || true
  if [[ "$ENABLE_AUTOSTART" -eq 1 ]]; then
    systemctl --user enable usb-dashboard.service || true
  fi
  if [[ "$START_NOW" -eq 1 ]]; then
    systemctl --user restart usb-dashboard.service || true
  fi
fi

echo ""
echo "✔ USB Dashboard installed successfully!"
echo "  • Run HUD:      usb-dashboard          (or 'usb-dashboard --windowed')"
echo "  • Settings UI:  usb-dashboard-settings (or 'System HUD Config' in app menu)"
echo "  • Diagnostics:  usb-dashboard --doctor"
echo "  • Service logs: journalctl --user -u usb-dashboard -f"
