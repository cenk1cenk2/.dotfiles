# Nota

- **Nota is on trial beside REAPER, installed by hand** (`nota-daw-bin`,
  the upstream AppImage repacked), so it is in no `pacman/*.txt` list. Its
  Linux audio is PulseAudio or ALSA through miniaudio with no JACK, so it
  runs through `pipewire-pulse`; pick the PulseAudio backend, since ALSA
  takes the Scarlett away from PipeWire.
- **Its launcher must hand yabridge the `wine-audio` Wine.** Nota scans and
  loads VST3s from `~/.vst3`, where yabridge's Windows plugins live. Started
  without `WINELOADER=/opt/wine-audio/bin/wine`, yabridge runs
  `~/.wine-audio` with the system Wine, which upgrades the prefix past the
  fork (the first plugin scan did exactly that). The `nota` package's
  `nota.desktop` overrides the packaged entry to set it, as REAPER's does;
  a prefix already upgraded is repaired with
  `WINEPREFIX=~/.wine-audio /opt/wine-audio/bin/wine wineboot -u`.
- **Plugins:** VST3 and VST2 only, scanned from Settings → Plug-ins by a
  separate `nota-scanworker`; the log is
  `~/.config/nota/logs/plugin-scan.log`.
- **Its latency is the buffer Nota asks for, not the graph's.** As a Pulse
  client it requests its own buffers (about 56 ms out and over 100 ms in at
  "Device default"); set the buffer in its status-bar menu (64-2048
  frames). `pipewire-pulse.conf.d/nota.conf` lowers the server's minimums
  for `Nota.App` to 128/96000 (in the same file), below pipewire-pulse's 128/48000 default,
  so a small request is not clamped. Pulse buffering still adds more than
  REAPER's JACK path.
- **Nota hangs on exit after `pipewire-pulse` restarts under it.** Its
  PulseAudio connection dies and miniaudio never reconnects; on quit
  `nota_engine_destroy` → `MiniaudioOutputStream::stop` → `ma_device_uninit`
  waits forever for the Pulse worker thread, which sits in
  `pa_mainloop_poll` (stack traces, 2026-12-14). SIGTERM does nothing;
  `pkill -9 -x Nota.App` and `wineserver -k` on `~/.wine-audio` clear it.
  Close Nota before restarting `pipewire-pulse`. The yabridge plugin host
  was idle and not part of it.
- **Nota uses the Scarlett only through "Virtual Interface for Nota In/Out".**
  Its miniaudio Pulse backend opens a multichannel device with
  PulseAudio's AIFF positions (`FL FLC FC FR FRC RC`, then `AUX0`… past
  six) and silently drops the AUX ones: on the real Scarlett, In 7-10
  (front inputs 1/2, line 3/4) read exact zeros in Nota's own meters while
  PipeWire delivered signal, and its Main pair landed on outputs 1 and 3. A
  `stream.rules` `audio.position` override does not rename a Pulse client's
  channels. `pipewire.conf.d/nota.conf` therefore creates Nota's own
  devices as two null-sink nodes in the PipeWire daemon:
  - **Out** (`nota_main`): stereo FL/FR into Scarlett outputs 1/2.
  - **In** (`nota_in`): six channels named exactly `FL FLC FC FR FRC RC`,
    so they pair 1:1 with Nota's stream: In 1/2 = Scarlett front inputs
    1/2, In 3/4 = S/PDIF (the Kemper), In 5/6 = desktop playback (the
    EasyEffects sink, before its processing; Nota itself plays through
    Out, so it is not in there).
  Low `priority.session` and the `90-select.conf` blocklist keep them
  from becoming defaults. `nota_in` and `nota_main` are what Nota saves as
  its selected devices, so keep the names. `nota_main`'s sink volume does
  not reach the Scarlett: a null sink's monitor ports ignore it.
- **The devices are wired by port links, not loopbacks.** WirePlumber's
  `nota-links.lua` (loaded by `wireplumber.conf.d/70-nota.conf`) holds the
  route table and links port to port whenever both ends exist, which covers
  login order, a replugged Scarlett and an EasyEffects restart. A
  `libpipewire-module-loopback` does the same job declaratively, but its
  capture side is a `Stream/Input/Audio` node: waybar's privacy module showed
  a recording whenever desktop audio played, and EasyEffects pulled the
  streams into its chains unless each was `node.dont-move`. Port links
  create no stream nodes. A changed route needs
  `systemctl --user restart wireplumber`; a changed device needs PipeWire
  itself restarted, with Nota closed.
- **Test recordings must be pinned away from EasyEffects.** It moves every
  recording stream onto its mic chain whatever `--target` says, and its gate
  turns a live input into silence. Measure with
  `pw-record --target <source> --channel-map AUX0,... -P stream.dont-remix=true -P node.dont-move=true`.
- **Nota's MCP server (`127.0.0.1:3900`) reads its own meters**:
  `get_track_meter`, `get_track_input`, `list_audio_inputs`. That is how the
  dropped channels were found.
- **The launcher sets `PULSE_LATENCY_MSEC=3`, which is what makes Nota
  low-latency.** Its input stream never passes the buffer setting to
  miniaudio (`MiniaudioInputStream` sets no `periodSizeInFrames`), so
  recording opened at 2400 frames (25 ms) whatever its buffer menu said;
  only playback followed it. libpulse reads `PULSE_LATENCY_MSEC` and
  overrides both directions' buffer attributes, giving 288 frames (3 ms)
  each way. `nota.conf`'s minimums let that through. Raise the value if
  it crackles under plugin load.
