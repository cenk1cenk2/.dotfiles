# Overlay (cards and submap hints)

- `scripts/overlay.py serve` (`overlay.service`, started from
  `99-autostart.lua`) owns two GTK4 layer-shell surfaces: the **card** that
  `dotlib.notify.Notification` draws stt/tts/copywriter progress on, and the
  **hints** shown while a Hyprland submap is active. swayosd keeps volume and
  brightness only.
- **Clients talk to it through `dotlib.overlay`**: JSON lines over
  `$XDG_RUNTIME_DIR/overlay.sock`, one kept connection per process, dropped
  silently when the daemon is down. Each `show` may carry a `position`
  (`center`, `bottom-right`); cards default to the corner, hints to the centre.
- **Hints come from Hyprland, not from the overlay's config**: the daemon
  follows `submap>>` on socket2 and reads `j/binds` for the active submap, so a
  bind inside a submap needs a `description` or it has no row. Submap names are
  icons only; the icon is the hint title and the waybar label.
- **Styling is the GTK theme's**: window background, `heading` / `title-2`
  label classes, `Gtk.ProgressBar`, and its `.keycap` style. The one rule of
  ours is the border, on the content box because GTK draws no CSS border on a
  toplevel's node, in the palette's `@bg_color_400` (swaync's notification
  border) because the theme's `@borders` is 12% white and invisible here.
- **A card's status pill belongs to the consumer.** `dotlib.notify.Status`
  is only a label and a symbolic icon; each script defines its own as class
  constants (`Stt.LISTENING`, `Tts.SPEAKING`, `Copywriter.REFINING`) and
  passes them in. `dotlib` names no phase of anyone's work. A `Status` may
  carry its own fill and text colour; without them the pill is the theme's
  `@accent_bg_color` / `@accent_fg_color` pair. The daemon applies a caller's
  colours as one display-wide rule over the card's pill, reloaded only when
  they change.
- **Keycaps are not `Gtk.ShortcutLabel`**, which capitalises every letter so
  `w` and `Shift+w` read alike. `Keycaps` is a box whose CSS name is set to
  `shortcut`, the only node the theme styles `.keycap` under; letters keep
  their case, capital only under Shift.
- The process re-execs itself with `LD_PRELOAD=/usr/lib/libgtk4-layer-shell.so`,
  which has to load before libwayland-client; without it
  `Gtk4LayerShell.is_supported()` is false and `serve` refuses to start.
