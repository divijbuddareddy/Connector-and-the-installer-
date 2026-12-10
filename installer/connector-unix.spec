# PyInstaller spec for Linux and macOS. Build on the target OS (PyInstaller cannot
# cross-build):   pyinstaller installer/connector-unix.spec --noconfirm
#
# Linux -> dist/face-attendance-connector/face-attendance-connector   (folder, used by build_deb.sh)
# macOS -> dist/Face Attendance Connector.app                         (used by build_pkg.sh)
import os
import sys

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
VERSION = os.environ.get("CONNECTOR_VERSION", "0.2.0")
IS_MAC = sys.platform == "darwin"

a = Analysis(
    [os.path.join(ROOT, "installer", "entry_unix.py")],
    pathex=[ROOT],
    datas=[(os.path.join(ROOT, "models"), "models")],
    hiddenimports=["cryptography.hazmat.primitives.ciphers.aead"],
    excludes=["matplotlib", "scipy", "pandas", "PyQt5", "PySide6", "IPython", "pytest",
              "win32timezone", "servicemanager", "win32serviceutil", "win32service", "win32event"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True,
    name="face-attendance-connector",
    console=not IS_MAC,          # macOS: no Terminal window when the app is opened
    # macOS signing (Developer ID + hardened runtime) is done afterwards by build_pkg.sh
)
coll = COLLECT(exe, a.binaries, a.datas, name="face-attendance-connector")

if IS_MAC:
    app = BUNDLE(
        coll,
        name="Face Attendance Connector.app",
        bundle_identifier="online.automationlabs.faceconnector",
        version=VERSION,
        info_plist={
            "CFBundleDisplayName": "Face Attendance Connector",
            "CFBundleShortVersionString": VERSION,
            "LSMinimumSystemVersion": "11.0",
            "NSHighResolutionCapable": True,
            # macOS shows this text when it asks for camera permission
            "NSCameraUsageDescription":
                "Face Attendance Connector uses the camera to recognise employees at the door "
                "and record their attendance in the HRMS.",
        },
    )
