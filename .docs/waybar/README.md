# Waybar modules

- Waybar reads its config once at startup and never re-reads it —
  `reload_style_on_change` covers `style.css` only. Renaming a
  script's CLI, or any `exec` / `exec-if` string, needs
  `systemctl --user restart waybar@<compositor>.service`. Without
  it the bar keeps invoking the old command and the module silently
  vanishes: a failing `exec-if` hides a module rather than reporting
  anything, and the command's own error surfaces only in the waybar
  journal (`journalctl --user -u 'waybar*'`).

- **A module can be limited to machines with `"hosts": [...]`**, an
  allow-list of short hostnames that waybar checks before building the module
  (undocumented in 0.16's man page, but honoured). `backlight` carries
  `["bat", "emanet"]`: with no screen backlight, waybar 0.16 falls back to any
  LED in the leds subsystem and shows 0%, and naming a missing `device` falls
  back the same way. A new laptop needs adding there.
- `hyprland.jsonc` is the only bar. `config.jsonc` holds the shared
  module definitions and `hyprland.jsonc` the compositor-specific ones;
  a module whose backing IPC is absent is instantiated and fails, so
  only `hyprland/*` modules belong in the latter.

- The `@define-color` palette lives once, at
  `wayland/.config/wayland/theme.css`, and `waybar`, `swaync` and
  `wlogout` each carry a `theme.css` symlink to it that their `style.css`
  imports. It used to sit inside the `sway` package with the other three
  pointing at it, so deleting sway silently broke all three themes.

- Custom module `signal` numbers come from `waybar-signal.sh`, which
  is the whole map: a module whose number is missing there is never
  poked and only refreshes on its `interval`.

- **`custom/pacman` must never take the pacman lock.** `waybar.hook` pokes
  it after every transaction, while yay may still have a `pacman -D` to run.
  `pamac checkupdates` locks `/var/lib/pacman/db.lck` and makes that fail
  with "unable to lock database"; `checkupdates` and `yay -Qua` do not.
