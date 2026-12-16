# Agent notification hook

`wayland/.config/wayland/scripts/notify.py` is the only hook, shared by
Claude Code (`Notification` in both profiles' `settings.json`), codex
(`PermissionRequest` and `Stop` in both `config.toml`s) and opencode (the
`plugins/notify/tui.js` client plugin in both config dirs) and Amp (the
`~/.config/amp/plugins/notify.ts` plugin both accounts load), all stowed from
`~/.agents/config/{claude,codex,opencode,amp}`. The vendor is the
subcommand, the profile label its argument: `notify.py codex laravel`. It
sits in the wayland scripts project rather than any vendor's package
because most of it is the tmux/kitty/hyprland focus chain, which no vendor
owns.

- **The payloads share** `cwd` and `session_id`, plus
  `transcript_path` from Claude and codex — and differ only in what names the
  event: Claude sends a ready-made `message`; codex and opencode send
  `hook_event_name`, with `tool_name` on `PermissionRequest` and the answer
  inline as `last_assistant_message` on `Stop`. opencode adds a `Question`
  event of its own. Nothing parses a codex or opencode transcript.

- **Codex alerts belong to a turn, not a process.** Only `Stop` and
  `PermissionRequest` with both `session_id` and `turn_id` count. The waiting
  lock also guards a short list of recent stops in `$XDG_RUNTIME_DIR/codex-stops.json`.
  A watched or dismissed stop still suppresses duplicates and late approvals
  for that turn. Separate approvals before the stop can each alert.
- **The picker and deck retire old Codex alerts** when the same thread has
  a newer turn in `$CODEX_HOME/thread_history_1.sqlite`. A terminal turn also
  clears its approval. A stop may precede the database update, so an
  in-progress row alone never cancels it. If the read-only lookup fails or
  the turn is missing, trust the hook and normal pane and process checks.
  OpenCode and Amp share the command but not this turn tracking.

- **Amp's plugin runs beside whichever Amp process runs the thread**: the TUI,
  or the `amp-runner@` systemd runner that serves threads the desktop app
  starts on this machine. `agent.end` goes out as `Stop` (cancelled turns and
  subagents skipped), the thread state turning `awaiting-approval` as
  `PermissionRequest` after 1.5 s, and every payload carries the thread's
  `url`. The profile label comes from `AMP_SETTINGS_FILE`
  (`~/.config/amp-kilic/settings.json` is `kilic`). It does nothing without
  `WAYLAND_DISPLAY` or `notify.py`, which keeps orbs and headless runners
  quiet. A runner's entry has no pane, so a click, the deck key and the
  Hyprland menu open the URL through `notify.py focus --url`, in `amp-desktop`
  when installed, and the plugin drops the entry with `notify.py dismiss
  --session` when the next prompt starts. `amp plugins exec` never calls the
  `agent.*` handlers; test with a real `amp -x` turn run outside the terminal,
  or `notify.py` stays quiet because its kitty window has focus. The Linux
  `amp-desktop` has one window and one instance, showing one account at a
  time, and opens every link there: a thread of the other account lands on
  a 403 "This Page Needs Another Account" until the window switches. A thread
  URL carries no account, so nothing on this side can route it.

- **opencode has no hooks, so a client (TUI) plugin stands in for them.** It
  runs in the terminal process, which is what hands `notify.py` the
  `TMUX_PANE` and kitty environment its focus check reads; a server plugin
  could run in a detached process with neither. `permission.asked` goes out as
  `PermissionRequest` with the permission's `action` as `tool_name`;
  `form.created` (a question waiting on an answer) as `Question`, an
  opencode-only event that reads "Waiting for your input" with the form's
  title as `tool_name` and context; and `session.execution.succeeded` /
  `failed` / `interrupted` as `Stop`, once per execution, carrying the newest
  assistant text since the last prompt from the client's message store. A
  permission alarms only after 1.5 s unanswered, because under hyprpilot's
  `--auto` the server still asks and the client replies at once; an interrupt
  for `shutdown` or `superseded` is silent. Subagent `Stop`s are skipped by
  `parentID` in the client's session store, which fills asynchronously, so a
  very short subagent can slip through. The client discovers `<config
  dir>/plugins/<name>/tui.*` by itself, so `cli.json` does not list it, and
  `opencode plugin list` shows whether it was found. `opencode run` loads no
  client plugins and never notifies.

- **`agents.toml` switches the hook's features per agent type**:
  `waiting`, `chime`, `bell` and `popup` in a `[vendors.<subcommand>]`
  table, read by pydantic-settings and all on by default. Codex leaves
  the bell to its TUI; the hook still chimes and shows the popup. Amp keeps
  `waiting` and `bell` and drops `chime` and `popup`, since its desktop
  app notifies on its own. A file that fails validation logs a warning and
  falls back to everything on.

- **A hook's `timeout` is a cancel deadline, never a delay**, and
  Claude Code does not enforce it at all on a hook with `async: true`.
  A notification that arrives late is never the timeout's doing.

- **`idle_prompt` notifications wait out
  `messageIdleNotifThresholdMs`**, 60000 by default and 0 here.
  `permission_prompt` fires immediately, so the "waiting for your
  input" one is the only kind that is ever late. The delay is a
  per-turn `setTimeout` armed when a turn completes and guarded on no
  dialog being on screen, so 0 costs one notification at the end of a
  turn rather than a poll.

- **Panes are named across tmux servers.** Besides `default` there are the
  tmux-toggle-popup server (`popup`, its sessions named
  `<session>/<popup>`) and Amp's `amp-terminal`, and every server numbers its
  panes from `%0`. `dotlib.agents.pane_ref` keeps the bare id on the default
  server and writes `%id@<server>` elsewhere; the hook records that from
  `$TMUX`, and `tmux_panes()` lists every live socket in
  `/tmp/tmux-<uid>/`, so the picker and deck see popup agents too.
  `notify.py focus` runs every tmux call with `-L <server>`. A popup session
  has no client while its popup is closed, so focus opens it through the
  plugin's own `#{@popup-toggle} --id <session>`, run with `run-shell` on the
  default server's freshest client, and raises kitty through that client,
  since a popup's client runs under the default server and not under kitty.
  A pane on any other client-less server is selected but cannot be shown.
- **Agents list most recently active first**, below the waiting ones in the
  picker and throughout the deck's sessions key and next/previous
  (`agents.recency`). tmux keeps no focus time, so a pane ranks by its
  window's last output (`window_activity`) and a busy agent rises on its own;
  an Amp thread ranks by its runner's `updated`; an app window with neither
  follows, in Hyprland's focus order (`focusHistoryID`), which has no time.
- **The hook stays quiet when the pane is already being watched**,
  which is what makes a 0 threshold liveable. `Notify.focused()` wants
  every layer to agree: the pane is active in its tmux window, that
  window is the session's current one, and kitty reports the OS window
  hosting a client attached to that session as focused with the tab
  and window active. `is_active` alone is not enough — kitty marks the
  active window of every tab, including tabs nobody is looking at.
  Anything unreadable answers no, so a broken step costs a redundant
  popup rather than a missed one.

- **That key is not a `settings.json` setting** — it has no entry in
  the settings schema, so Claude Code reads it only from the
  `.claude.json` beside each profile's stowed files: app-managed state,
  outside stow, rewritten by live sessions, and carried by nothing in
  this repo. Set it by hand with that profile's sessions closed, and
  expect a new profile or a rebuilt machine to start at the 60 s
  default until someone does.
