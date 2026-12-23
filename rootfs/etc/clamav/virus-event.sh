#!/usr/bin/env bash

/usr/bin/dbus-send --system / net.nuetzlich.SystemNotifications.Notify "string:Virus found!" "string:Signature detected by clamav: $CLAM_VIRUSEVENT_VIRUSNAME in $CLAM_VIRUSEVENT_FILENAME"
