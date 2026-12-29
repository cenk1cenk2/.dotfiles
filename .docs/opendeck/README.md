# OpenDeck (Stream Deck)

- **The `opendeck/` package is not stowed**, for the same reason as OBS: the app
  and its plugins rewrite these files in place. It is copied by
  `./install.py opendeck`, and **OpenDeck must be stopped first**
  (`systemctl --user stop app-opendeck@autostart.service`) or it overwrites the
  deploy on exit. It also rewrites the profile JSON in its own formatting after
  a restart, semantically identical — take its bytes rather than fighting it.
- **`settings/` is gitignored and must stay that way.** It holds live
  credentials: a Home Assistant long-lived token and a Spotify refresh token,
  access token and client secret. `plugins/` is gitignored too, 39M of
  downloaded bundles and binaries that are reinstalled from the OpenDeck UI,
  except our own `dev.kilic.*.sdPlugin` folders.
- **Our plugins' code lives in `opendeck/.config/opendeck/scripts/`**, one uv
  project: `deck.py` is the shared runtime (WebSocket loop, press/hold
  timing, state/title/image updates sent only on change), and `speech.py`,
  `sound.py`, `system.py` are the plugins. A `plugins/dev.kilic.<name>.sdPlugin/`
  folder holds only `manifest.json`, a `bin/` launcher that execs the script,
  and `icons/`. Being copied, the deployed `uv.lock` is regenerated next to the
  deployed copy; copy it back into the repo when dependencies change.
- **A plugin's tracebacks are only in its own log**,
  `~/.local/share/opendeck/logs/plugins/<plugin>.sdPlugin.log`, not the
  journal. An exception in a draw or `override` kills the whole plugin
  process, so every key of that plugin stops at once; check that log after
  every deploy.
- **A profile key's `action.plugin` is the plugin folder name, `.sdPlugin`
  included.** A key naming a plugin that is not loaded is dropped from the
  profile on load, with no error.
- **OpenDeck's environment has no `.zshenv` exports**, so anything needing the
  AI API keys runs as `zsh -c '<script> "$@"' zsh <args>`; through plain `sh`
  it fails with a 401.
- **The Home Assistant plugin renders `serviceData` twice**: nunjucks in the
  plugin with an empty context, then HA itself, because a press is sent as an
  `execute_script` sequence. An HA template there (relative steps like
  `states(...) + 5`) must be wrapped in `{% raw %}…{% endraw %}`.
- **The system plugin only queries a GPU driving a connected display.** Every
  NVML call restarts the driver's runtime-PM idle timer, so a hybrid laptop's
  sleeping dGPU is never asked; see `.docs/bat/`.
- **Plugins write into the images tree**, so those files are theirs, not ours:
  the twelve multiobs Record / Pause / Scene icons on `Capture` (regenerated as
  a set on OBS connect), `Sound/Keypad.0.0` (pipewire, encodes the device name),
  and `HA/Keypad.13.0` (the sensor value rendered into the artwork). Replacing
  one is overwritten on the next event. A key whose `states[].image` points into
  `plugins/` has no file at all and is the plugin's to draw. Our own plugins
  draw the same way: the volume gauges, the play key (cover art, progress) and
  the System charts send data URIs that OpenDeck saves over the key's image
  files, so their source icons live in the plugin's `icons/` instead.
- **Several profile files are permanently dirty** and that is expected:
  `Default.json` carries the stopwatch's running text, `Music.json` the
  current track and position, and `Speech.json`, `Sound.json` and
  `System.json` the live titles and states our plugins set. The deck-level `profiles/sd-*.json` holds only
  `selected_profile`, so it is gitignored outright.
- Icons are 144x144 SVGs whose glyphs are Tela's own path data, recoloured to
  `#17191e` and knocked out of a coloured tile, with a dark plate across the top
  because most labels render `alignment: top, size: 13`. The keys OpenDeck draws
  text through the middle of get a dark key and a coloured glyph instead.
- Multiobs exposes `bgColorActive` / `bgColorInactive` / `bgColorIntermediate` /
  `fgColor` per key in the profile JSON. Setting those beats supplying an image,
  because they cannot be overwritten the way a file can.
- **Focus comes from Hyprland's event socket, never a poll.**
  `scripts/hyprland.py` holds the deck's own Hyprland IPC (`Hyprland`) and
  `Focus`, which follows `.socket2.sock` on a background thread, re-seeds from
  `j/activewindow` after every reconnect, and keeps the focused window's class,
  title and address. A key that acts on the focused window reads `Focus` on
  press instead of calling `hyprctl`. `activewindowv2` sends the address
  without `0x`, which the IPC and `send-key.py` want, so `Focus` adds it.
- **An agent desktop app's window is an agent like a tmux pane.**
  `dotlib.agents.WINDOWS` maps window classes to vendors, and
  `agents.windows(clients, focused)` shapes their windows as `running` shapes
  panes, with a `window` address where `pane` would be. It takes Hyprland's
  client list rather than asking, so each caller keeps its own IPC: the deck
  re-lists only when `Focus.windows` moved (window opened, closed, moved or
  retitled), the menu once per run. The sessions key, the menu and their
  next/previous step focus such an entry through `hl.dsp.focus`.
- **The Amp window lists as one entry per desktop thread.** The amp notify
  plugin (`~/.agents`, `config/amp/.config/amp/plugins/notify.ts`), running in
  an `amp-runner@` runner with no `TMUX_PANE`, writes each top-level thread to
  `$XDG_RUNTIME_DIR/agents/amp/<thread>.json` (url, title, state, profile,
  cwd, the plugin process's pid) on every title or state change.
  `agents.threads()` reads them on each call, drops a file whose pid is gone,
  and hides a thread idle for `THREAD_IDLE_SECONDS`, since Amp has no event
  for a thread closing. Such an entry carries `url` and `state` and is focused
  through `notify.py focus --url`; `agents.on_screen` marks it seen when the
  Amp window's title names its page. The menu drops a thread already in the
  waiting list. A new plugin version reaches a runner only when it restarts.
- **A key that switches to another app says so in yellow.** `Plugin.override(key)`
  returns an `Override(press=..., hold=...)` naming the app each side drives
  instead of its usual target. The overridden side's writing turns One Dark
  yellow (`#e5c07b`) and keeps its text, with a tag naming the app beside it:
  the hold hint along the bottom, or the label along the top, which the image
  then draws itself since OpenDeck's title takes no colour. Every key that
  follows focus goes through `override`, so yellow writing always means "this
  now drives <app>". The agents picker's press, for one, starts Amp's own
  dictation while an `amp-desktop` window has focus and stops Amp's take
  wherever focus is; otherwise it is the usual stt dictation. Holding the
  shortcut down through `hl.dsp.send_key_state` does not trigger Amp's
  hold-to-send.
- **Target apps are detected, never named by a caller.** Every `stt toggle`
  and `stt kill` checks each registered target (`SttTarget.all_hooks()`), so
  every dictation key (both modes' `s`, the deck, and Ctrl+Shift+D, which
  `hyprland/.config/hypr/applications.lua` binds for `amp-desktop` and replays
  to every other window) hands a take to Amp when Amp records or has focus.
  `--no-targets` opts one call out. A target is an `SttTargetHooks`: its
  `name`, `owns` (is this Hyprland client the target's), `records` (do the
  capturing binaries include its take), and `start` / `stop` / `cancel`. `Stt`
  takes a list of them and drives them in `hand_to_target`; adding a target is
  an `SttTarget` value plus a hooks class, and no caller changes. While
  the target records, `toggle` sends its stop (Enter for Amp) to its window
  wherever focus is; otherwise it starts a take (Ctrl+Shift+D) only in a
  focused target window. Amp's own second Ctrl+Shift+D (stop without sending)
  is no longer reachable from the keyboard. A started take ducks and pauses
  playback like an stt take, and the process follows the capture stream until
  it closes, so the room comes back however the take ends. A live stt take of
  our own still wins: `toggle` stops it first. `stt kill` (recording mode's
  `q`, the deck's STT hold) likewise kills a take of ours, and with none
  sends the target's `cancel` hook (Escape for Amp) wherever focus is, which
  discards the take unsent. The stt waybar module follows
  the targets' capture streams too, so a take shows as `󰍬 amp` however it
  started.
- **Whether a program records comes from its capture stream, never from the
  deck's memory.** `dotlib.microphone.Capturing` follows PipeWire's
  source-output events through `pulsectl` and keeps the binaries holding a
  capture stream open; Amp dictating shows up as `amp-desktop`. A take started
  or stopped in the app itself is seen like one from the deck: while Amp
  records, the agents key draws its tile in the live yellow the STT keys use,
  and both its press and hold stop and send the take, marked as overridden for
  `amp`.
- **Dictation is yellow while it records, red while paused and orange while it
  works**, on the deck's STT tiles and the stt waybar module.
- **Amp does not expose a voice call's mute, nor whether it is in a call or a
  dictation.** Mute only sets `track.enabled = false` in the page, so the
  capture stream stays open and uncorked, and both modes can hold a playback
  stream. A muted call therefore shows as recording. The page labels its button
  "Turn Microphone On" while muted, so the accessibility tree may carry the
  state, but Amp does not publish one as started here; untested.
