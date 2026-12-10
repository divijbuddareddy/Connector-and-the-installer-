# Connector on Ubuntu and macOS

The Connector runs on Windows, Ubuntu (22.04 or newer) and macOS (11 or newer).
It's the same program with the same settings window, cameras and HRMS connection. Only the
installer and the way it runs in the background differ.

| | Windows | Ubuntu | macOS |
|---|---|---|---|
| Installer | `FaceAttendanceConnector-Setup.exe` | `face-attendance-connector_<ver>_amd64.deb` | `FaceAttendanceConnector-<ver>-mac-arm64.pkg` (M-series) or `-x86_64.pkg` (Intel) |
| Runs in the background as | Windows service | systemd service `face-attendance-connector` | LaunchAgent `online.automationlabs.faceconnector` |
| Starts | at boot | at boot | when the user logs in (turn on automatic login) |
| Data folder | `C:\ProgramData\FaceAttendanceConnector` | `/var/lib/face-attendance-connector` | `~/Library/Application Support/FaceAttendanceConnector` |
| Secrets encrypted with | Windows DPAPI | AES-256-GCM, key file readable only by the service and group `faceconn` | AES-256-GCM, key file in the user's private folder |

## Building the installers

Each installer must be built on its own operating system. The easiest way is GitHub:

1. Open the repo on GitHub, go to **Actions**, choose **Build Linux and Mac installers**, then **Run workflow**.
2. After about 15 minutes, download the files from **Artifacts** at the bottom of the run.

The workflow runs the tests, builds the `.deb` and both `.pkg` files, installs each one on a
fresh machine and checks that it starts. macOS build minutes on a private repo count 10× against
the GitHub Actions allowance.

To build by hand instead:

- **Ubuntu:** `sudo apt install python3-venv python3-tk dpkg-dev`, then `bash installer/linux/build_deb.sh`
- **Mac:** install Python from python.org and the Xcode command line tools, then `bash installer/macos/build_pkg.sh`

## Installing at the client

**Ubuntu**
1. `sudo apt install ./face-attendance-connector_0.2.0_amd64.deb`
2. Log out and log back in. This adds you to the `faceconn` group, which the settings window needs.
3. Open **Face Attendance Connector** from the app menu. Connect and add cameras the same way as on Windows.

The service is already running. Check it with `systemctl status face-attendance-connector`.
Uninstall with `sudo apt remove face-attendance-connector`; this keeps the data. Use `purge` to delete everything.

**macOS**
1. Double-click the `.pkg`. If it's unsigned, macOS blocks it: go to **System Settings → Privacy & Security → Open Anyway**.
2. The settings window opens after installing. Connect, add cameras, and press **Test** on a USB camera once, then allow camera access when macOS asks.
3. Turn on **automatic login** (System Settings → Users & Groups) so attendance restarts after a power cut. The installer already stops the Mac sleeping while it's on power.

Uninstall with `sudo sh "/Library/Application Support/FaceAttendanceConnector/uninstall.sh"` (add `--purge` to delete the data too).

## Signing the Mac installer (optional)

Without signing, clients see the "Open Anyway" step. To remove it you need an Apple Developer account
($99/year). Set these variables before running `build_pkg.sh`:

```
MAC_APP_IDENTITY="Developer ID Application: <Company> (<TEAMID>)"
MAC_INSTALLER_IDENTITY="Developer ID Installer: <Company> (<TEAMID>)"
NOTARY_PROFILE=<name used with: xcrun notarytool store-credentials>
```

## Known limits

- Data can't be moved between operating systems. Each OS encrypts it differently, so a moved PC must be connected again with a new setup key.
- The Mac service only runs while a user is logged in. macOS doesn't allow camera access before login.
- IP (RTSP) cameras work the same on all three systems. USB webcams use V4L2 on Linux and AVFoundation on Mac.
- The Linux `.deb` is built for x86_64. For ARM boxes such as Raspberry Pi 5, run `build_deb.sh` on that box.
