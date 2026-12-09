"""Windows service host (CON-14: starts at boot with nobody logged in).

    python -m connector.winservice install     (as Administrator)
    python -m connector.winservice start
Build with PyInstaller into FaceConnectorService.exe; the installer registers it.
"""
import logging
import sys
import threading

import servicemanager
import win32event
import win32service
import win32serviceutil

from .cli import setup_logging
from .runner import run_forever


class ConnectorWindowsService(win32serviceutil.ServiceFramework):
    _svc_name_ = "FaceAttendanceConnector"
    _svc_display_name_ = "Face Attendance Connector"
    _svc_description_ = "Reads door cameras, recognises employees and sends IN/OUT events to the HRMS."

    def __init__(self, args):
        super().__init__(args)
        self._stop_evt = threading.Event()
        self._hwait = win32event.CreateEvent(None, 0, 0, None)

    def SvcStop(self):
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
        self._stop_evt.set()
        win32event.SetEvent(self._hwait)

    def SvcDoRun(self):
        servicemanager.LogMsg(servicemanager.EVENTLOG_INFORMATION_TYPE, servicemanager.PYS_SERVICE_STARTED,
                              (self._svc_name_, ""))
        setup_logging()
        logging.getLogger("connector").info("service starting")
        run_forever(self._stop_evt)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        servicemanager.Initialize()
        servicemanager.PrepareToHostSingle(ConnectorWindowsService)
        servicemanager.StartServiceCtrlDispatcher()
    else:
        win32serviceutil.HandleCommandLine(ConnectorWindowsService)
