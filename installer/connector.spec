# PyInstaller spec: builds three programs into one folder (dist/FaceAttendanceConnector)
#   FaceConnectorService.exe   the Windows service (no window)
#   FaceConnectorSettings.exe  the settings window
#   connector.exe              command line tool (pair, add-camera, test-camera, list, run)
import os
ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
hidden = ["win32timezone", "servicemanager", "win32serviceutil", "win32service", "win32event"]
datas = [(os.path.join(ROOT, "models"), "models")]

def analysis(script):
    return Analysis([os.path.join(ROOT, script)], pathex=[ROOT], datas=datas, hiddenimports=hidden,
                    excludes=["matplotlib", "scipy", "pandas", "PyQt5", "PySide6", "IPython", "pytest"])

a_svc, a_ui, a_cli = analysis("installer/entry_service.py"), analysis("installer/entry_ui.py"), analysis("installer/entry_cli.py")
MERGE((a_svc, "svc", "svc"), (a_ui, "ui", "ui"), (a_cli, "cli", "cli"))

def exe(a, name, console):
    return EXE(PYZ(a.pure), a.scripts, [], exclude_binaries=True, name=name, console=console)

COLLECT(exe(a_svc, "FaceConnectorService", True), a_svc.binaries, a_svc.datas,
        exe(a_ui, "FaceConnectorSettings", False), a_ui.binaries, a_ui.datas,
        exe(a_cli, "connector", True), a_cli.binaries, a_cli.datas,
        name="FaceAttendanceConnector")
