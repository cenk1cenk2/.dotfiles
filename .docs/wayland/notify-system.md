# Notifications from system services

- **`notify-system` is how anything outside the session notifies the desktop**, with no sudo rule: `notify-system --title <title> --body <body> --urgency critical --icon dialog-warning`. It lives in `rootfs/usr/local/bin`, where services that cannot read `/home` can run it, and takes notify-send's display options. Callers never name the transport, so replacing it touches this script and its listener alone.
- **It broadcasts on the system bus** and `scripts/notify_system.py serve` (`notify-system.service`, started from `99-autostart.lua`) hands each message to `notify-send`. With no graphical session nothing listens, and the message is dropped.
- **The message is the signal `systembus-notify` defined**, `net.nuetzlich.SystemNotifications.Notify` with a title and a body, because `earlyoom -n` sends exactly that. Options follow as further strings spelled as notify-send flags. A message without any is taken for an alert: critical, with a warning icon.
- **Do not install `systembus-notify` beside it.** Both listen to the same signal, so every message shows twice.
- **Options that need an answer are left out** (`--action`, `--wait`, `--print-id`, `--replace-id`): a signal carries nothing back. To replace an earlier popup, pass the same `--hint string:x-canonical-private-synchronous:<tag>`.
- **Any local process can broadcast**, so the listener passes only the options it knows and never goes through a shell. A rejected option value falls back to the plain alert rather than losing it.
- **Only critical gets past Do Not Disturb** in swaync.
