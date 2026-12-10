#!/usr/bin/env bash
# Builds dist/face-attendance-connector_<version>_<arch>.deb on Ubuntu / Debian.
#
# Needs (one time):  sudo apt install python3 python3-venv python3-tk dpkg-dev
# Run from anywhere:  bash installer/linux/build_deb.sh
#
# Build on the oldest Ubuntu you want to support (e.g. 22.04): the program then
# also runs on newer versions, but not the other way round. Build on arm64 for
# arm64 boxes (e.g. Raspberry Pi 5).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
VERSION="${CONNECTOR_VERSION:-0.2.0}"
ARCH="$(dpkg --print-architecture)"
PKG="face-attendance-connector"
VENV="$ROOT/build/venv-linux"
STAGE="$ROOT/build/deb/${PKG}_${VERSION}_${ARCH}"

echo "==> Python environment"
python3 -c "import tkinter" 2>/dev/null || { echo "Install python3-tk first: sudo apt install python3-tk"; exit 1; }
[ -d "$VENV" ] || python3 -m venv "$VENV"
"$VENV/bin/pip" install -q --upgrade pip
# headless OpenCV: the Connector never opens OpenCV windows, and this avoids needing libGL / Qt
"$VENV/bin/pip" install -q "opencv-python-headless>=4.9" "numpy>=1.26" "psutil>=5.9" "cryptography>=42" "pyinstaller>=6"

echo "==> Face models"
if [ ! -f models/yunet.onnx ] || [ ! -f models/sface.onnx ]; then
    "$VENV/bin/python" scripts/download_models.py
fi

echo "==> PyInstaller"
CONNECTOR_VERSION="$VERSION" "$VENV/bin/pyinstaller" installer/connector-unix.spec --noconfirm \
    --distpath "$ROOT/build/dist-linux" --workpath "$ROOT/build/work-linux"

echo "==> Package layout"
rm -rf "$STAGE"
mkdir -p "$STAGE/DEBIAN" "$STAGE/opt" "$STAGE/lib/systemd/system" "$STAGE/usr/share/applications"
cp -a "$ROOT/build/dist-linux/$PKG" "$STAGE/opt/$PKG"
install -m 644 installer/linux/face-attendance-connector.service "$STAGE/lib/systemd/system/"
install -m 644 installer/linux/face-attendance-connector.desktop "$STAGE/usr/share/applications/"
for s in postinst prerm postrm; do install -m 755 "installer/linux/$s" "$STAGE/DEBIAN/$s"; done

SIZE_KB="$(du -sk "$STAGE" | cut -f1)"
cat > "$STAGE/DEBIAN/control" <<EOF
Package: $PKG
Version: $VERSION
Section: misc
Priority: optional
Architecture: $ARCH
Installed-Size: $SIZE_KB
Depends: adduser, systemd
Maintainer: Automation Labs <support@automationlabs.online>
Description: Face Attendance Connector
 Reads the office door cameras, recognises enrolled employees and sends
 IN/OUT attendance events to the HRMS. Runs as a background service that
 starts at boot; open "Face Attendance Connector" from the app menu to connect
 it to the HRMS and add cameras.
EOF

mkdir -p "$ROOT/dist"
OUT="$ROOT/dist/${PKG}_${VERSION}_${ARCH}.deb"
dpkg-deb --root-owner-group --build "$STAGE" "$OUT"
echo
echo "Built $OUT"
echo "Install on the client PC with:  sudo apt install ./$(basename "$OUT")"
