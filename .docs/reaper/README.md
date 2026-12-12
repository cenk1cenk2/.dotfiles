# DAW (REAPER, Scarlett 8i6, Windows plugins)

- **`audio.txt` is the opt-in.** `install.sh audio.txt` installs REAPER,
  yabridge and `realtime-privileges` and adds the user to `realtime`
  (rtprio and unlimited memlock, from the next login).
- **REAPER only draws on X11.** Under the session's `GDK_BACKEND=wayland`
  it starts, connects to JACK and never maps a window, and every later
  launch hands off to that invisible instance (`activating running
  instance...done`) and exits. The `reaper` package's
  `cockos-reaper.desktop` starts it with `GDK_BACKEND=x11`; from a terminal
  run `GDK_BACKEND=x11 reaper`.
- **REAPER ignores the GTK theme.** Its menus, menu bar and dialogs are
  drawn by its own SWELL layer from `/usr/lib/REAPER/libSwell.colortheme`;
  the `reaper` package stows `~/.config/REAPER/libSwell-user.colortheme`
  over it in the `theme.css` palette, read at REAPER start. The arrange view
  and mixer are the REAPER theme (`.ReaperThemeZip`), a separate layer.
  Only that one file is stowed: the rest of `~/.config/REAPER` is
  app-managed and rewritten on exit. The desktop entry carries
  `TryExec=reaper`, so on machines without REAPER the package stows inert.
- **REAPER's buffer comes from `jack.conf.d/reaper.conf`**, a `jack.rules`
  entry matching `application.process.binary = "reaper"` that forces the
  quantum to 128 and the rate to 96000 however REAPER is started, and does
  nothing where REAPER is absent. The rate is forced too because
  `allowed-rates` lets the graph follow a 44.1 kHz stream, and with the
  Scarlett pinned at 96 kHz the graph then resamples both directions. In
  `pw-top` the Scarlett input is the driver row, so its `QUANT` and `RATE`
  are the graph's; the output and REAPER are the `+` rows under it. REAPER talks JACK, which is `pipewire-jack`, so no `pw-jack`
  or JACK server is involved. The forced quantum applies to the whole
  graph, so the EasyEffects mic chain runs at 128 too while REAPER is open.
  `default.clock.min-quantum` is 32 so a request that small is honoured; the
  1024 default still applies whenever nothing asks for less.
- **The Scarlett's own node settings add latency on top of the quantum.**
  `api.alsa.headroom` is extra buffering, and USB audio is an ALSA batch
  device, so PipeWire adds one `api.alsa.period-size` as well. Both live in
  the Scarlett rules of `50-alsa-config.conf`. The rules pin the interface
  to 96 kHz, so REAPER's 128 samples are 1.3 ms per buffer.
- **Windows plugins (Kemper PROFILER Native) run through yabridge.** The
  released yabridge 5.1.1 loses mouse clicks on any Wine newer than 9.21
  ([yabridge#409 — mouse clicks on Wine 9.22+](https://github.com/robbert-vdh/yabridge/issues/409));
  `master` carries the fix but no release does yet, so on the current Wine
  the AUR `yabridge-git` (built from `master` HEAD, whatever its stale
  `pkgver` says) is installed by hand in its place. Its PKGBUILD builds the
  32-bit bitbridge, which fails to link (`cannot find -lole32`) because
  Arch's Wine is pure WoW64 with no 32-bit Unix side; build with
  `-Dbitbridge=false` and drop `yabridge-host-32` from `package()`, which
  costs only 32-bit Windows plugins. It also needs `options=(!lto)`:
  makepkg's `-flto=auto` leaves winegcc unable to generate the Wine import
  thunks, and the host fails with `undefined reference to __wine$func$...`.
  Arch's own `yabridge` PKGBUILD carries both settings.
- **Plugins run on `wine-audio`, not the system Wine.** `packages/wine-audio`
  builds giang17's Wine fork (Direct2D and DirectComposition work) into
  `/opt/wine-audio`, and REAPER's desktop entry hands it to yabridge through
  `WINELOADER`. The prefix is `~/.wine-audio`, created and only ever run by
  that Wine: a prefix touched by the system Wine is upgraded past it, and
  two Wine versions cannot share one prefix's server (`version mismatch`).
- **Per machine, by hand:** in `alsa-scarlett-gui` turn INST on for the
  guitar input and Direct Monitor off, or the dry signal is heard under the
  amp; in REAPER pick the JACK audio system, arm the track with input
  monitoring on.
- **Measure, do not estimate:** loop an output to an input with a cable and
  run `jack_iodelay` for the real round trip; `pw-top`'s `ERR` column counts
  xruns while playing.
- **The Scarlett clocks the graph and is the default device.** WirePlumber
  gives the Scarlett's nodes `priority.driver` and `priority.session`
  3000/3100 and the Profiler's 500; at equal pro-audio defaults either could
  drive, and a newly plugged Profiler became the default sink and source.
  REAPER's JACK auto-connect wires its first ports to the default device, so
  with the Scarlett as default its inputs land on `in1`/`in2` and the master
  on the Scarlett's outputs 1/2 by themselves. A choice made in a mixer is
  saved in `~/.local/state/wireplumber/default-nodes` and overrides the
  priorities.
- **Extra interfaces reach REAPER through a `qpwgraph` patchbay.** REAPER
  needs more JACK inputs (4 for the Profiler on `in3`/`in4`), and
  auto-connect never wires a non-default device; a saved, activated
  patchbay restores those links whenever REAPER or the device appears, as
  long as `qpwgraph` runs.
