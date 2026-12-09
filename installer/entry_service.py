import sys
from connector import winservice
import servicemanager, win32serviceutil

if __name__ == "__main__":
    if len(sys.argv) == 1:
        servicemanager.Initialize()
        servicemanager.PrepareToHostSingle(winservice.ConnectorWindowsService)
        servicemanager.StartServiceCtrlDispatcher()
    else:
        win32serviceutil.HandleCommandLine(winservice.ConnectorWindowsService)
