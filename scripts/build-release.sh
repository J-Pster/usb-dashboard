#!/usr/bin/env bash
set -euo pipefail

# Build Linux release artifacts (.deb package + portable .tar.gz + SHA256SUMS.txt)
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VERSION="${1:-$(python3 -c "import sys; sys.path.insert(0, '$ROOT_DIR'); from usb_dashboard import __version__; print(__version__)")}"
VERSION="${VERSION#v}"

DIST_DIR="$ROOT_DIR/dist"
STAGE_DIR="$(mktemp -d)"
trap 'rm -rf "$STAGE_DIR"' EXIT

mkdir -p "$DIST_DIR"

echo "==> Building USB Dashboard Linux release v${VERSION}"

# ---------------- 1. Debian / Ubuntu .deb package ----------------
DEB_ROOT="$STAGE_DIR/deb"
mkdir -p \
  "$DEB_ROOT/DEBIAN" \
  "$DEB_ROOT/usr/share/usb-dashboard-app" \
  "$DEB_ROOT/usr/bin" \
  "$DEB_ROOT/usr/share/applications" \
  "$DEB_ROOT/usr/share/icons/hicolor/scalable/apps" \
  "$DEB_ROOT/usr/share/fonts/truetype/usb-dashboard" \
  "$DEB_ROOT/usr/lib/systemd/user"

cp -r "$ROOT_DIR/usb_dashboard" "$DEB_ROOT/usr/share/usb-dashboard-app/"
cp -r "$ROOT_DIR/assets" "$DEB_ROOT/usr/share/usb-dashboard-app/"
find "$DEB_ROOT/usr/share/usb-dashboard-app" -name '__pycache__' -type d -exec rm -rf {} +

cp "$ROOT_DIR/assets/fonts/"*.ttf "$DEB_ROOT/usr/share/fonts/truetype/usb-dashboard/"
cp "$ROOT_DIR/assets/icons/"*.svg "$DEB_ROOT/usr/share/icons/hicolor/scalable/apps/"

cat > "$DEB_ROOT/usr/bin/usb-dashboard" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
export PYTHONPATH="/usr/share/usb-dashboard-app${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m usb_dashboard.cli "$@"
EOF
chmod 755 "$DEB_ROOT/usr/bin/usb-dashboard"

cat > "$DEB_ROOT/usr/bin/usb-dashboard-settings" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
export PYTHONPATH="/usr/share/usb-dashboard-app${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m usb_dashboard.cli --settings "$@"
EOF
chmod 755 "$DEB_ROOT/usr/bin/usb-dashboard-settings"

sed 's|__EXEC_HUD__|/usr/bin/usb-dashboard|g' \
  "$ROOT_DIR/desktop/com.joaopster.UsbDashboard.desktop" \
  > "$DEB_ROOT/usr/share/applications/com.joaopster.UsbDashboard.desktop"

sed 's|__EXEC_SETTINGS__|/usr/bin/usb-dashboard-settings|g' \
  "$ROOT_DIR/desktop/com.joaopster.UsbDashboardSettings.desktop" \
  > "$DEB_ROOT/usr/share/applications/com.joaopster.UsbDashboardSettings.desktop"

sed 's|__EXEC_HUD__|/usr/bin/usb-dashboard|g' \
  "$ROOT_DIR/systemd/usb-dashboard.service" \
  > "$DEB_ROOT/usr/lib/systemd/user/usb-dashboard.service"

cat > "$DEB_ROOT/DEBIAN/control" <<EOF
Package: usb-dashboard
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: all
Maintainer: Joao Pster <joao@joaopster.com>
Depends: python3 (>= 3.10), python3-gi, python3-gi-cairo, gir1.2-gtk-4.0, gir1.2-adw-1, gir1.2-gdkpixbuf-2.0, librsvg2-common, fontconfig
Description: Native GTK 4 + Libadwaita retro-modern HUD for mini USB/HDMI displays
 Displays CPU, RAM, GPU, temperatures, Claude and Antigravity AI quotas,
 Linear tasks, WakaTime coding stats, and Sentry issues on a secondary
 mini display (960x640 / 70mm x 50mm) with a Libadwaita Quick Setup app
 and JSON CLI controls.
EOF

cat > "$DEB_ROOT/DEBIAN/postinst" <<'EOF'
#!/usr/bin/env bash
set -e
command -v fc-cache >/dev/null 2>&1 && fc-cache -f /usr/share/fonts/truetype/usb-dashboard >/dev/null 2>&1 || true
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database /usr/share/applications >/dev/null 2>&1 || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q /usr/share/icons/hicolor >/dev/null 2>&1 || true
exit 0
EOF
chmod 755 "$DEB_ROOT/DEBIAN/postinst"

DEB_OUT="$DIST_DIR/usb-dashboard_${VERSION}_all.deb"
dpkg-deb --build --root-owner-group "$DEB_ROOT" "$DEB_OUT"

# ---------------- 2. Portable Linux .tar.gz bundle ----------------
TAR_NAME="usb-dashboard-${VERSION}-linux"
TAR_ROOT="$STAGE_DIR/$TAR_NAME"
mkdir -p "$TAR_ROOT"

cp -r \
  "$ROOT_DIR/usb_dashboard" \
  "$ROOT_DIR/assets" \
  "$ROOT_DIR/bin" \
  "$ROOT_DIR/desktop" \
  "$ROOT_DIR/systemd" \
  "$ROOT_DIR/install.sh" \
  "$ROOT_DIR/uninstall.sh" \
  "$ROOT_DIR/README.md" \
  "$ROOT_DIR/DESIGN.md" \
  "$ROOT_DIR/LICENSE" \
  "$TAR_ROOT/"
find "$TAR_ROOT" -name '__pycache__' -type d -exec rm -rf {} +

TAR_OUT="$DIST_DIR/${TAR_NAME}.tar.gz"
tar -C "$STAGE_DIR" -czf "$TAR_OUT" "$TAR_NAME"

# ---------------- 3. Checksums ----------------
(
  cd "$DIST_DIR"
  sha256sum "$(basename "$DEB_OUT")" "$(basename "$TAR_OUT")" > SHA256SUMS.txt
)

echo "Built:"
ls -lh "$DEB_OUT" "$TAR_OUT" "$DIST_DIR/SHA256SUMS.txt"
