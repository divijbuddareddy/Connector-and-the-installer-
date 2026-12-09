# Face Attendance Connector

Windows app that reads a client's existing cameras (RTSP / NVR / DVR / USB webcam), recognises enrolled
employees on the PC, decides IN or OUT, and sends only those events to the HRMS over HTTPS.
Video and camera passwords never leave the PC. Built from the PRD *Face Recognition Attendance v1.0*.

## Status

| Area | State |
|---|---|
| Pairing, offline queue, batching, retries, template sync, heartbeat, revocation | Built, tested against the mock server |
| RTSP link builders (Hikvision, Dahua, CP Plus, paste URL), USB webcam, test-connection errors | Built; real RTSP formats still need a real camera/NVR |
| Face detection + matching (YuNet + SFace), 2-of-5 frames, margin, cool-down, cross-camera de-dupe, Entry/Exit/Both | Built; verified end to end on a video file with the real models |
| Settings window (connect, add camera, test, draw door area) | Built; builds and opens, not yet clicked through by a person |
| Windows service, installer | Scripts written (see `installer/`); see "Build the installer" |
| Real HRMS endpoints | **Not built yet** — this repo talks to `mock_server/` which follows `docs/api-contract.md` |
| Snapshots UI, auto-update, code signing, log upload, Linux build | Later (PRD P1/P2) |

## Quick start (developer)

```powershell
pip install -r requirements-dev.txt
python scripts/download_models.py          # YuNet + SFace into models/
python -m pytest tests -q                  # 29 tests; 1 more with a face photo:
$env:FACECONN_TEST_FACE="C:\path\to\one_face.jpg"; python -m pytest tests -q

python -m mock_server.server --port 8099   # fake HRMS; prints a dev setup key (TEST-KEY1)
$env:FACECONN_HOME="$PWD\.devdata"         # keep dev data out of ProgramData
python -m connector pair --server http://127.0.0.1:8099 --company ABC_PVT_LTD --key TEST-KEY1 --name "Dev PC"
python -m connector add-camera --name "Laptop cam" --kind usb --direction entry
python -m connector add-camera --name "Phone" --kind url --url http://PHONE-IP:8080/video --direction entry
python -m connector add-camera --name "Main door" --brand Hikvision --ip 192.168.1.100 --username view --password '...' --channel 1
python -m connector test-camera cam_main_door --save-preview preview.jpg
python -m connector run                    # or: python -m ui.app  for the settings window
```

## Layout

```
connector/     service code: store (encrypted), api_client, sync loops, camera, vision, matcher,
               decision rules, pipeline, runner, Windows service host, CLI
ui/            settings window (tkinter)
mock_server/   stand-in for the HRMS Attendance API (development only)
installer/     PyInstaller spec + Inno Setup script
tests/         unit, integration (against the mock) and an end-to-end test with real models
docs/          api-contract.md — what the real HRMS must implement
```

## Connecting to the real HRMS later
Only the base URL changes (`--server https://hrms.example.com`). The HRMS side must implement
`docs/api-contract.md` and build face templates with the same SFace model. Then re-run the PRD section 16
acceptance list.

## Build the installer
```powershell
pip install -r requirements-dev.txt
python scripts/download_models.py
pyinstaller installer/connector.spec --noconfirm        # -> dist/FaceAttendanceConnector/
# Install Inno Setup 6, then:
iscc installer/connector.iss                             # -> dist/FaceAttendanceConnector-Setup.exe
```
The installer registers `FaceConnectorService.exe` as an auto-start Windows service with crash restart
and adds a Start menu shortcut for the settings window. An unsigned installer triggers SmartScreen and
antivirus warnings; a code-signing certificate is an open PRD question (#3).

## Security notes
- Token, camera passwords, face templates and the event queue are encrypted with Windows DPAPI
  (machine scope, so the service and the settings window can both read them). Off Windows (dev/CI only)
  they are stored unencrypted.
- Logs never contain passwords (URLs are masked) or names.
- Face model files are licensed separately (YuNet MIT, SFace Apache-2.0); confirm before shipping.
