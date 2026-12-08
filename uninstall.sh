#!/usr/bin/env bash
# Uninstaller for USB Dashboard (Native Linux)
set -euo pipefail

PURGE=0
if [[ "${1:-}" == "--purge" ]]; then
  PURGE=1
fi

if command -v systemctl >/dev/null 2>&1; then
  systemctl --user disable --now usb-dashboard.service >/dev/null 2>&1 || true
fi

rm -rf "$HOME/.local/share/usb-dashboard-app"
rm -rf "$HOME/.local/share/fonts/usb-dashboard"
rm -f "$HOME/.local/bin/usb-dashboard" \
      "$HOME/.local/bin/usb-dashboard-settings" \
      "$HOME/.local/share/icons/hicolor/scalable/apps/usb-dashboard.svg" \
      "$HOME/.local/share/icons/hicolor/scalable/apps/com.joaopster.UsbDashboard.svg" \
      "$HOME/.local/share/icons/hicolor/scalable/apps/com.joaopster.UsbDashboardSettings.svg" \
      "$HOME/.local/share/applications/usb-dashboard.desktop" \
      "$HOME/.local/share/applications/usb-dashboard-settings.desktop" \
      "$HOME/.local/share/applications/com.joaopster.UsbDashboard.desktop" \
      "$HOME/.local/share/applications/com.joaopster.UsbDashboardSettings.desktop" \
      "$HOME/.config/systemd/user/usb-dashboard.service"

if command -v systemctl >/dev/null 2>&1; then
  systemctl --user daemon-reload >/dev/null 2>&1 || true
fi
if command -v fc-cache >/dev/null 2>&1; then
  fc-cache -f >/dev/null 2>&1 || true
fi
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1 || true
fi

if [[ "$PURGE" -eq 1 ]]; then
  rm -rf "$HOME/.config/usb-dashboard"
  echo "✔ USB Dashboard removed (including ~/.config/usb-dashboard)."
else
  echo "✔ USB Dashboard removed. Config preserved at ~/.config/usb-dashboard (use --purge to remove)."
fi
