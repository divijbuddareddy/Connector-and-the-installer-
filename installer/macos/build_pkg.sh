#!/usr/bin/env bash
# Builds dist/FaceAttendanceConnector-<version>-mac-<arch>.pkg on a Mac.
#
# Needs: macOS 11+, Xcode command line tools (xcode-select --install),
#        Python 3.11+ from python.org (its Tk works; Homebrew python needs python-tk).
# Run:   bash installer/macos/build_pkg.sh
#
# The .pkg runs only on the chip it was built on: build on Apple Silicon for M1/M2/M3
# Macs, and on an Intel Mac for Intel Macs.
#
# Optional signing (removes the "cannot be opened" warning; needs an Apple Developer account):
#   MAC_APP_IDENTITY="Developer ID Application: Your Co (TEAMID)"
#   MAC_INSTALLER_IDENTITY="Developer ID Installer: Your Co (TEAMID)"
#   NOTARY_PROFILE=<profile saved with: xcrun notarytool store-credentials>
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
VERSION="${CONNECTOR_VERSION:-0.2.0}"
ARCH="$(uname -m)"
ID=online.automationlabs.faceconnector
APP_NAME="Face Attendance Connector.app"
VENV="$ROOT/build/venv-mac"
STAGE="$ROOT/build/pkgroot"
PY="${PYTHON:-python3}"

echo "==> Python environment"
"$PY" -c "import tkinter; tkinter.Tcl()" || { echo "This Python has no working Tk. Use the python.org installer."; exit 1; }
[ -d "$VENV" ] || "$PY" -m venv "$VENV"
"$VENV/bin/pip" install -q --upgrade pip
"$VENV/bin/pip" install -q "opencv-python-headless>=4.9" "numpy>=1.26" "psutil>=5.9" "cryptography>=42" "pyinstaller>=6"

echo "==> Face models"
if [ ! -f models/yunet.onnx ] || [ ! -f models/sface.onnx ]; then
    "$VENV/bin/python" scripts/download_models.py
fi

echo "==> PyInstaller"
CONNECTOR_VERSION="$VERSION" "$VENV/bin/pyinstaller" installer/connector-unix.spec --noconfirm \
    --distpath "$ROOT/build/dist-mac" --workpath "$ROOT/build/work-mac"
APP="$ROOT/build/dist-mac/$APP_NAME"

if [ -n "${MAC_APP_IDENTITY:-}" ]; then
    echo "==> Signing the app (hardened runtime)"
    codesign --deep --force --timestamp --options runtime \
        --entitlements installer/macos/entitlements.plist \
        --sign "$MAC_APP_IDENTITY" "$APP"
    codesign --verify --deep --strict "$APP"
fi

echo "==> Package layout"
rm -rf "$STAGE" "$ROOT/build/pkg-scripts"
mkdir -p "$STAGE/Applications" "$STAGE/Library/LaunchAgents" \
         "$STAGE/Library/Application Support/FaceAttendanceConnector" "$ROOT/build/pkg-scripts"
ditto "$APP" "$STAGE/Applications/$APP_NAME"
install -m 644 "installer/macos/$ID.plist" "$STAGE/Library/LaunchAgents/$ID.plist"
install -m 755 installer/macos/uninstall.sh "$STAGE/Library/Application Support/FaceAttendanceConnector/uninstall.sh"
install -m 755 installer/macos/scripts/preinstall installer/macos/scripts/postinstall "$ROOT/build/pkg-scripts/"

# Always install to /Applications (the LaunchAgent points there), never "relocate" to an old copy
COMPONENTS="$ROOT/build/components.plist"
pkgbuild --analyze --root "$STAGE" "$COMPONENTS"
/usr/libexec/PlistBuddy -c "Set :0:BundleIsRelocatable false" "$COMPONENTS"

mkdir -p "$ROOT/dist"
OUT="$ROOT/dist/FaceAttendanceConnector-$VERSION-mac-$ARCH.pkg"
SIGN_ARGS=()
[ -n "${MAC_INSTALLER_IDENTITY:-}" ] && SIGN_ARGS=(--sign "$MAC_INSTALLER_IDENTITY" --timestamp)
pkgbuild --root "$STAGE" --component-plist "$COMPONENTS" --scripts "$ROOT/build/pkg-scripts" \
    --identifier "$ID" --version "$VERSION" --install-location / ${SIGN_ARGS[@]+"${SIGN_ARGS[@]}"} "$OUT"

if [ -n "${NOTARY_PROFILE:-}" ] && [ -n "${MAC_INSTALLER_IDENTITY:-}" ]; then
    echo "==> Notarizing (takes a few minutes)"
    xcrun notarytool submit "$OUT" --keychain-profile "$NOTARY_PROFILE" --wait
    xcrun stapler staple "$OUT"
fi

echo
echo "Built $OUT"
[ -z "${MAC_INSTALLER_IDENTITY:-}" ] && echo "Unsigned: on the client Mac, right-click the .pkg > Open (or System Settings > Privacy & Security > Open Anyway)."
exit 0
