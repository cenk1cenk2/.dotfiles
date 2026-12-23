#!/usr/bin/env bash

/usr/local/bin/notify-system --urgency critical --icon dialog-warning --title "Virus found!" --body "Signature detected by clamav: $CLAM_VIRUSEVENT_VIRUSNAME in $CLAM_VIRUSEVENT_FILENAME"
