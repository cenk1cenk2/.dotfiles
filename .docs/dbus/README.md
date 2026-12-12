# Session bus and keyring

- **The user `dbus-broker` runs with `LimitNOFILE=65536`** (`dbus/.config/systemd/user/dbus-broker.service.d/`).
  At the default 1024 it dies at about 500 peers, since it holds a socket and a
  pidfd for each, and its exit takes uwsm and every app with it. The journal
  shows `sockopt_get_peerpidfd ... Too many open files` from `dbus-broker-launch`.
- **What crossed the limit was `granted`.** Every `granted credential-process`
  call opens the Secret Service and waits on the bus, with no timeout, for a
  locked collection to unlock. A burst of them against a keyring still
  unlocking at login aborts `gnome-keyring-daemon`
  (`perform_next_unlock: assertion failed`), and the restarted daemon comes up
  locked, so every caller hangs. The burst came from the Amp runner's
  Kubernetes MCP server; the fix and the runner's ordering live in
  `~/.agents` (see its `CLAUDE.md`).
- **PAM unlocks `login` correctly at greetd login**, through the enabled
  `gnome-keyring-daemon.socket`; the `unable to locate daemon control file`
  line before it is the auth stage running before the user manager exists, and
  the two XDG autostart entries are skipped outside GNOME.
- **`org.freedesktop.secrets` activates the systemd unit**: the `dbus` package
  overrides the system activation file with one carrying
  `SystemdService=gnome-keyring-daemon.service`. The stock file runs the daemon
  itself, so after a crash the broker started a second daemon
  (`dbus-:1.2-org.freedesktop.secrets@0.service`) beside the unit's restart,
  each locked and prompting. `dbus-broker-launch` logs `Ignoring duplicate
  name` for the `/usr/share` copy, which is how to check the override took.
  A daemon restarted after login has lost the PAM password either way and
  prompts once.
- **`granted/.granted/config` is stowed**: it holds the browser settings only.
  granted rewrites it in place (`O_TRUNC` through the symlink), so a setting
  changed with `granted` shows up as a repo diff. Credentials and SSO tokens
  stay in the keyring, never in this file.
