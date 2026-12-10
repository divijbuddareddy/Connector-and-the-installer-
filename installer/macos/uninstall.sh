#!/bin/sh
# Removes Face Attendance Connector from this Mac.
#   sudo sh "/Library/Application Support/FaceAttendanceConnector/uninstall.sh"
# Add --purge to also delete the settings, cameras and queued events of the logged-in user.
set -e
if [ "$(id -u)" != "0" ]; then echo "Run with sudo"; exit 1; fi
LABEL=online.automationlabs.faceconnector
USER_NAME="$(stat -f%Su /dev/console)"
if [ -n "$USER_NAME" ] && [ "$USER_NAME" != "root" ]; then
    launchctl bootout "gui/$(id -u "$USER_NAME")/$LABEL" 2>/dev/null || true
fi
rm -f "/Library/LaunchAgents/$LABEL.plist"
rm -rf "/Applications/Face Attendance Connector.app"
pkgutil --forget "$LABEL" >/dev/null 2>&1 || true
if [ "${1:-}" = "--purge" ] && [ -n "$USER_NAME" ]; then
    rm -rf "/Users/$USER_NAME/Library/Application Support/FaceAttendanceConnector"
fi
rm -rf "/Library/Application Support/FaceAttendanceConnector"
echo "Face Attendance Connector removed."
