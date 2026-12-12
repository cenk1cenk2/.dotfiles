# UWSM environment files

- `uwsm/env-*` files are selected and sourced by UWSM's environment
  preloader for the active compositor/session profile. UWSM exports the
  resulting environment delta to systemd and D-Bus activation
  environments, marks those variables for cleanup, and unsets them
  during session shutdown.

- Do **not** add defensive `unset` lines just because another
  `uwsm/env-*` profile exports a variable. Profiles do not need to clean
  up each other's exports. Only unset a variable when it can be
  inherited from outside the selected UWSM profile and the selected
  profile must actively neutralize that inherited value.

## Unit-scoped environment from a profile

- **Everything a `uwsm/env-*` file exports reaches every unit and app**, since
  UWSM pushes it into the systemd and D-Bus activation environments. A
  variable meant for a few units only must not be exported there.
- **The pattern:** the profile writes a `KEY=value` file under
  `$XDG_RUNTIME_DIR`, and each unit that should see it carries a drop-in with
  `EnvironmentFile=-%t/<name>.env`. The profile decides whether the variable
  exists; the drop-in decides who gets it.
- **The leading `-` is what makes it shareable.** A missing file is a no-op,
  so the drop-ins ship to every machine and act only where a profile writes
  the file. A profile-specific `Environment=` line cannot do that.
- **The common `env` removes the file before a profile may write it.** The
  runtime dir outlives a session, and `env` is sourced ahead of the profile
  files, so a login under another profile starts without a stale value.
- **The file is in place before the compositor starts**: the preloader
  (`wayland-wm-env@`) runs the env files, then `wayland-wm@` starts and reads
  its drop-ins. It works on the compositor unit itself as well as on session
  services.
- **A unit's children inherit the variable**, so anything the compositor
  spawns directly carries it too; see the launcher note below.
- A drop-in in a new directory needs a re-stow (`--no-folding` links per
  file) and `systemctl --user daemon-reload`.
- No package uses the pattern today.

## Launching apps (`uwsm app`)

- **The launcher starts everything through `uwsm app`**: `M.menu` in
  `hyprland/.config/hypr/definitions.lua` runs rofi with
  `-run-command 'uwsm app -- {cmd}'`, so each app lands in its own unit under
  `app-graphical.slice` instead of piling up in the compositor's unit.
- **The default unit type is a scope, and a scope keeps the caller's
  environment.** rofi starts the app and systemd only adopts the running
  process, so the app inherits from rofi, which inherits from Hyprland. A
  variable scoped to the compositor unit therefore leaks into every launched
  app unless the launcher drops it (`env -u VAR rofi ...`).
- **`uwsm app -t service`, or `UWSM_APP_UNIT_TYPE=service`, has systemd start
  the app instead.** Its output goes to the journal and it is no child of the
  launcher. Whether uwsm forwards the caller's environment into such a unit
  is unverified; measure `/proc/<pid>/environ` before relying on it as an
  environment boundary.
- **Session services are units, not children of Hyprland**:
  `99-autostart.lua` starts a list of `*.service` units, and XDG autostart
  entries run as `app-<name>@autostart.service`. Both get the session
  environment, never the compositor unit's own.
- Terminals opened by a keybind are direct children of Hyprland, and so is
  everything typed into them.
