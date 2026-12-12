# Icons

- The GTK, Qt, rofi and xsettingsd icon theme is `Tela-yellow-dark`, installed
  at `/usr/share/icons/`. It is **not a pacman package** and appears in no
  `pacman/*.txt` list, so a rebuilt machine has eight tracked files pointing at
  a theme that is not there; `index.theme` inherits `hicolor,Adwaita,breeze`, so
  the fallback is Adwaita rather than nothing.
- **Notification icons are freedesktop names, never absolute paths** —
  `notify-send -i` and the overlay both resolve a name through the configured theme,
  so a name follows the theme and degrades to Adwaita, where a hardcoded path
  simply breaks. `OsdIcon` in `dotlib/notify.py` is the shared set.
- **105 icon names in Tela carry literal `NaN` in their path data.** GTK 4.22
  spins on one, leaking gigabytes a second until the process drawing it (the
  overlay, swayosd) is OOM-killed — which
  is why `OsdIcon.SPEAKER` is `audio-volume-high` and not `audio-speakers`.
  Grep a candidate for `NaN` before adopting it; among the affected are
  `text-markdown`, `text-x-markdown`, `network-no-route` and `torrent`.
- Tela encodes volume and signal *level* with `opacity=".3"` rather than with
  shape, so `audio-volume-muted` renders as an unmuted speaker at any size where
  the fade is not obvious, and promoting the faded parts makes it identical to
  `audio-volume-high`. It ships no slashed speaker at all.
- `*.svg` is deliberately **not** in git-lfs: the whole set is ~81 KB of text
  that deltas well, and LFS would cost readable diffs, `git blame` and
  three-way merges. Fonts and raster art stay in LFS, where the size is real.
