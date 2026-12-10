"""One program for Linux and macOS.

    face-attendance-connector                 opens the settings window
    face-attendance-connector run             the background service (systemd / launchd)
    face-attendance-connector <command> ...   command line (pair, add-camera, list, usb, ...)

On macOS this is the app's main program, so the camera permission macOS asks for
belongs to "Face Attendance Connector" for both the window and the service.
"""
import sys

# macOS passes -psn_0_NNN when an app is opened from Finder on old versions
args = [a for a in sys.argv[1:] if not a.startswith("-psn_")]

if args:
    from connector.cli import main as cli_main
    sys.exit(cli_main(args))
else:
    from ui.app import main as ui_main
    ui_main()
