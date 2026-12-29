# Python scripts

## Dependencies & entry points

- `pyproject.toml` + uv shebang trampoline:

  ```
  #!/usr/bin/env -S sh -c 'd="$(dirname "$0")"; uv sync -q --project "$d" && exec "$d/.venv/bin/python" "$0" "$@"'
  ```

  Resolves the project from the script's own directory regardless of
  the shell's cwd (compositor keybinds hand us whatever working dir they
  have). `uv sync` bootstraps or updates `.venv` and exits, then `exec`
  replaces the shell with the venv's Python, so nothing of uv stays
  resident. `uv run` would: it stays the parent of every script it
  starts, ~20 MB each, which adds up across waybar's per-bar watchers
  and the deck plugins. PEP 723 inline metadata explicitly ignores
  project deps, so we stay with project-mode.

- **Never set `compile-bytecode = true` under `[tool.uv]`.** With it,
  every sync re-runs a full compile pass over the venv, ~100 worker
  processes even when nothing changed, enough to keep several cores busy
  under waybar's modules alone. Python caches `.pyc` on first import by
  itself.

- **Waybar status modules are watchers, not polls.** `status --watch`
  (`dotlib.waybar.watch`) stays up, reads state in-process and prints a
  line only on change; an empty `text` hides the module, so these
  modules carry no `interval`, `exec-if` or `signal`. A polled module
  starts the whole script, imports and all, on every tick of every bar.

- Single-script tools get their own `pyproject.toml` next to the
  script when they deserve pinned deps. Shared helpers live under a
  `lib/` package that imports normally.

- Re-export public names through `lib/__init__.py` using `from X
  import Y as Y`. Ruff treats that as an explicit public re-export
  (silences F401); LSP rename still works because those are real
  imported names. **No `__all__`** — the string entries in it don't
  refactor with symbol renames.

## CLI: click, class-based

- Each script has a class that owns its CLI. `cli = click.Group(...)`
  is a class attribute; subcommands hang off `@cli.command("name")`.
  `if __name__ == "__main__": MyClass.cli()` is the entrypoint.

- **Command callbacks are named `cmd_<verb>`, never the bare verb.**
  Decorating `def start():` inside a class where a method `start`
  also exists silently replaces the method with a `click.Command`
  object — `self.start()` then invokes the CLI runner instead of
  the method. We hit this with `start` / `stop` / `kill` / `run`.
  Always prefix the callback with `cmd_` and pin the subcommand
  name via `@cli.command("<verb>")` so the CLI-facing name stays
  clean.

- Class constants (`WAYBAR_MODULE`, `ICON`, `SYSTEM_PROMPT`, `log`)
  live on the class, not at module top. Module level only for
  things used across multiple classes or before a class definition.

- Flag help strings are **short**, end with a period, lean on click's
  defaults. `help="Text source."` — not a paragraph. click already
  prints the default, the choices, the type.

## Shared library: `dotlib`

- The scaffolding every scripts project needs lives once, in the `dotlib`
  package at `wayland/.config/wayland/lib/` (deployed
  `~/.config/wayland/lib`): `cli` (create_logger, RunResult, run),
  `desktop` (the headless flag), `notify`. Domain code stays in its own
  project — `hyprctl`, `rofi`, `window_icons` in hyprland; `stt`, `tts`,
  `waybar` and friends in wayland.

- `enrich` is in `dotlib` too, because two projects ask an LLM: the wayland
  scripts (`speech`, `copywriter`) and `remsi`, whose AI cutter used to carry
  its own copy of the chat-completions client.

- Each consumer declares it as a uv path dependency with
  `editable = true`, so an edit to `dotlib` is live in every consumer on
  the next run with **no `uv sync`**. A brand-new module still needs a
  re-stow, because the deploy is per-file symlinks (`--no-folding`).

- **The path is relative to the DEPLOYED location, not the repo.** uv
  resolves a path dependency against the directory holding the pyproject
  it reads, and stow deploys that file as a symlink, so a repo-relative
  path resolves to nothing. Hence three different strings for one target:
  `../lib`, `../../wayland/lib`, `../../.config/wayland/lib`. A script run
  from the repo checkout fails loudly rather than silently wrong.

- **The root `pyproject.toml` is the one repo-relative exception.** It
  backs `install.py` and `migrate.py`, which run from the checkout and are
  never stowed, so its `dotlib` path is `wayland/.config/wayland/lib`.
  They use the same uv trampoline, click and rich as every other script, and
  pydantic models validate `.install.toml` before anything is planned:
  provisioning installs `uv` through mise before it runs `task deploy:run`.

- `dotlib/__init__.py` is deliberately **empty** — import submodules
  directly (`from dotlib.cli import create_logger`). An eager `__init__`
  would drag `rich` into consumers that only want a stdlib-only module.

- `jumpy` keeps its own **inlined copy of the Hyprland IPC**. Hyprctl is
  hyprland's domain and lives in that project; jumpy is a user command that
  happens to speak the same protocol, so it carries the subset it needs
  rather than coupling to a package it otherwise has nothing to do with.
  Keep the two in step by hand if the IPC changes.

  It is no longer stdlib-only — it uses click, rich and `dotlib` like every
  other script here. Home Assistant drives it over ssh, where neither `uv`
  nor `~/.local/bin` is on PATH, so its `shell_command` entries prepend the
  mise shims and call it by full path (`cluster/workloads/home-assistant!69`).
  That is what made the venv reachable and retired the stdlib-only rule.

- **`jumpy`'s positional operands are fixed from outside this repo.**
  `jumpy sound <class> <name>` and `jumpy display <profile>` are the
  spellings Home Assistant sends across ~23 call sites, which is why `sound`
  and `display` take `nargs=-1` and match on the operands instead of
  declaring proper click subcommands. Do not "tidy" them into
  `jumpy sound set ...`; that breaks automations in another repo.
  `jumpy sound` also takes `output` / `input` / `camera` for the class and a
  device's readable name. The card and media names those callers send are
  matched first, first device wins, so a readable name never changes what an
  existing call selects.

## Logging: rich, stderr for traces

- `dotlib.cli.create_logger(verbose)` is the only way scripts set up
  logging. Installs a `RichHandler` on the root logger bound to
  `sys.stderr`. `--verbose` / `-v` flips level to DEBUG; default
  INFO. Call once in the click group callback.

- **Don't guard `log.debug(...)` with `isEnabledFor`.** The logger
  gates it automatically. Guarding is dead code.

## Stdout policy: per-script, not global

Two buckets. Pick the one that matches how the script is actually
used; don't assume one pattern fits all:

- **Pipe-involved scripts** (waybar modules, stdin/stdout sinks,
  anything whose output is parsed by another tool, e.g.
  `speech.py | hyprpilot ctl prompts send`): **stdout is for the
  payload only**. No `print("…")` for prose. Status / progress goes
  through `log.*` which lands on stderr. Use explicit
  `sys.stdout.write(...)` for the pipe-intended bytes.
  `copywriter`, `recorder`, `speech` all fall here.

- **Interactive scripts** (operator runs the command, reads the
  output on-screen, never pipes): **stdout is allowed for pretty
  output** — `rich.Console()` writing rules, tables, panels
  directly to stdout is fine. Keep the logger on stderr for
  timestamped traces / subprocess spawns so `-v` stays scannable.
  `remsi` fits here. The convention is two consoles:
  ```py
  console = Console()                        # stdout — prose
  _log_console = Console(file=sys.stderr,    # stderr — traces
                         stderr=True)
  ```

Whichever bucket: **nothing gets printed to stdout accidentally.**
If in doubt, ask; defaulting to pipe-only is the safe call.

## Rich output when scripts can use stdout

For the interactive bucket, use rich directly instead of stuffing
markup into `log.info` strings. It composes better and reads
cleaner on output:

- `dotlib.view` — the shared look for status and listing output:
  `section(console, title, *rows)` for a yellow rule over aligned rows,
  `bar`, and `mark` / `choices` for a green `●` on what is current and a dim
  `○` on the rest. Use it before building a `Table` by hand.
- `console.rule("[bold yellow]Section[/]")` — horizontal divider
  with a title. Better than `log.info("── Section ──")`.
- `console.print(f"key: [bold]{value}[/]")` — key-value prose,
  no timestamp prefix.
- `rich.table.Table(show_header=True, box=None)` — tabular output
  (timelines, before/after comparisons). Add columns, add rows,
  `console.print(table)`.
- `rich.syntax.Syntax(text, "json")` — highlighted code / config.
- `dotlib.cli.attention(console, *lines)` — the `ACTION NEEDED` banner and
  bell for what only the operator can do. Collect those steps while the
  script runs and print them once, as the very last output: a line saying
  why, then the complete command to copy. A run that needs nothing prints
  no banner. Details of a pending change sit directly under the row that
  counts it, never only behind `-v`.

Log messages still take rich markup (`markup=True` on the
handler) — keep `log.info("spawn: %s", ...)` plain; use markup
for per-item results (`log.info("  filler: [red]%s[/]", …)`).

## Subprocess discipline

- Wire `stdout` / `stderr` manually at each spawn site. We had a
  helper once; pulled it out because call shapes vary too much
  (capture / inherit / redirect) to abstract without awkwardness.

- **Always** call `log.debug("spawn: %s", " ".join(cmd))` before the
  subprocess call so `--verbose` traces every process we fork.

- Capturing callers (`subprocess.run(..., capture_output=True)`)
  dump `proc.stderr` through `log.debug("<tool> stderr: %s", ...)`
  after the call so verbose mode still surfaces the tool's chatter
  even when stdout is programmatic.

- Non-capture callers set both `stdout=sys.stderr` and
  `stderr=sys.stderr` explicitly. Inherit-stdout leaks into the
  user's pipe.

- Level policy: INFO for one-off user-facing spawns (enrichment
  CLIs, agent processes). DEBUG for waybar-polling / status spawns.

- **Every spawn that can block gets a `timeout`.** `dotlib.cli.run`
  starts the child in its own session and a timeout kills the whole
  process group, then `wait()`s it. Both matter: the AI CLIs fork
  children of their own (claude runs node, opencode spawns a local
  server), so killing the direct child orphans the rest, and an
  unreaped child stays a zombie for the life of the parent — which
  for a forked `copywriter` worker is unbounded. Callers catch
  `subprocess.TimeoutExpired`; `run` re-raises it rather than
  folding it into a returncode.

- **`Chime.play()` detaches by default.** It returns in ~10ms
  rather than the ~0.6s the tone lasts, so the popup or the write a
  chime announces is not held up by its own announcement.
  `wait=True` is for the callers that need the tone finished before
  the next line runs — `speech.py`'s mic-live cue, which has to be
  heard at full volume before the playback suppressor ducks it.
  Detached players are swept on the next `play()`, so a caller that
  outlives many chimes collects no zombies.

## Adapter pattern

Where a script talks to multiple providers (enrichment backends,
input sources, output sinks, AI agents), each provider is an
adapter class with a `Protocol` interface. The CLI flag picks the
adapter; the rest of the code never knows which one.

- Protocols live next to the adapters (`lib/enrich.py` has
  `EnrichAdapter` + `EnrichProvider` enum + two concrete classes).
  New adapters are pluggable by adding an enum value + a class; no
  core changes.

- **One call site: `match` inline.** CLI wiring is a `match` on the
  Provider enum value inside the click command callback — no factory,
  no indirection, the match lives with the flag it reads from.

- **Three or more call sites: one spec dataclass + one factory.**
  `lib/enrich.py` carries `EnrichSpec` (every knob every backend
  takes) and `build_enricher(spec, …)`; callers fill the spec from
  their flags and never name an adapter class. This replaced three
  duplicated `match` blocks — `copywriter.py` plus two in
  `speech.py`, where the socket override path had silently drifted
  into supporting fewer options than the CLI path. Don't reach for
  this until the duplication is real.

- **Delegate the vendor matrix rather than modelling it.** The
  claude / opencode / codex adapters collapsed into one that shells
  out to `hyprpilot <profile> --file`: the profile already carries
  model, permission mode, MCP set and the vendor's config-dir env,
  so a new agent backend is a hyprpilot config entry, not a class.
  `spec.model` names a model id for http and a profile id for
  hyprpilot — one flag, resolved per adapter. Profile ids are unprefixed
  (`claude/haiku`) and resolve under a config overlay from
  `~/.agents/config/hyprpilot`; the adapter passes `--config-profile
  personal`.

- hyprpilot only ever passes `--append-system-prompt`, so an agent
  profile keeps its vendor's own agent identity. Enrichment
  profiles therefore need `mcp.enabled: false` and a
  `system_prompt` reset, and those must be set in a **patch**, not
  on the profile body — patches fold over profiles, so a profile
  field silently loses to the root patch.

- Secrets cross process boundaries as the *name* of an env var, not
  the value — `EnrichSpec.api_key_env` is resolved at call time, so
  the key never enters speech's socket JSON.

## Typing & style

- **Don't quote forward-ref return types.** `def foo() -> Foo:`,
  not `def foo() -> "Foo":`. Use `from __future__ import
  annotations` at the module top so all annotations are strings at
  runtime regardless.

- **No backwards-compat wrappers.** Renames delete the old name in
  the same commit; this is a private codebase with one caller. A
  function that just forwards to the new name is dangling code.

- **Inline single-use helpers.** A three-line function called from
  exactly one site adds a search hop for readers. Inline it. If it
  grows to something that deserves its own name, extract later.

- **Brief docstrings.** First line says what. Follow with *why* or
  *gotchas* only when non-obvious. Two-line getters skip the
  docstring entirely.

- **No redundant comments.** `# increment counter` above `counter
  += 1` is noise. Comments explain *why* the code exists, not what
  it does.

## Exception handling

- Multi-type `except` clauses go **unparenthesised**:
  `except FileNotFoundError, ConnectionRefusedError:`. PEP 758 made
  that form legal in 3.14, `requires-python` pins `>=3.14`, and ruff's
  formatter strips the parens once it infers that target. Adding them
  back starts an edit war with the next format run.
