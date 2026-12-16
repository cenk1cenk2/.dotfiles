# CLAUDE.md

Repository knowledge base for agent sessions. These are personal Arch Linux
dotfiles for a Wayland desktop (Hyprland under UWSM) on several hosts. Each
top-level folder is a package mirroring its target tree. The claude, codex,
opencode, amp and hyprpilot packages live in `~/.agents/config/`, with their
rules in `~/.agents/CLAUDE.md`. Everything here and under `.docs/` is an
established rule: apply it to every change without re-discussion.

Linux (Arch, Wayland) is the only deployment target. `Taskfile.yml` has no
darwin path, and a config directive that reads as macOS-specific is not
automatically dead; see `.docs/kitty/`.

## Where knowledge lives

- **`.docs/<package>/` holds what is known about one package**, named exactly
  like the package folder; `.docs/<topic>/` holds what spans packages: script
  conventions (`python`), a host (`bat`), the icon theme (`icons`). Read the
  matching folder before working in that area, and the `python` one before
  writing or touching any script. `ls .docs` is the index.
- **A folder's `README.md` is its knowledge base**; other files beside it
  are sub-areas or procedures (`.docs/reaper/setup.md`).
- **New knowledge goes to the narrowest folder it is true for.** This file
  keeps only what holds for the whole repository.

## How it deploys

- **Hosts are set up by Ansible playbooks that live outside this
  repository.** On a host, `task deploy:linux` runs both halves below.
- **Stowed packages:** `task deploy:linux:user` runs stow with
  `--no-folding` over the package list in that task, so every file is its
  own symlink. A folder missing from that list is never stowed, which is how
  `.docs/`, `packages/` and the copied packages stay out of `~`. A new
  package is added to the list; a new directory inside a stowed package
  needs a re-stow. `task plan -- <package>` is the dry run.
- **Copied packages:** `install.py` places the packages stow cannot symlink
  (below): `task deploy:linux:system` the `/`-targeted ones,
  `task deploy:linux:user` the home-targeted ones after stowing. `task check`
  diffs them all read-only.
- **System packages:** `pacman/.config/pacman/*.txt` are opt-in lists,
  installed per machine with `install.sh <list>`; a list's `case` branch in
  `install.sh` carries its one-time setup.
- **Every host gets every stowed package**, so host-specific config guards
  itself: `TryExec=` in desktop entries, WirePlumber rules matched on a
  device name, waybar's `"hosts"`. A file that would misbehave on a host
  without the hardware or program needs such a guard.
- **`packages/<name>/` holds PKGBUILDs built here** rather than taken from
  the repositories or the AUR. Build out of tree, so the clone and build
  stay out of the repository:
  `BUILDDIR=~/scratch/<name>/build SRCDEST=~/scratch/<name>/src PKGDEST=~/scratch/<name>/pkg makepkg`.
  makepkg rewrites `pkgver` in place, which shows up as a diff.

## `install.py` and `migrate.py`

- **`install.py` copies the packages stow cannot symlink**, driven by a
  `.install.toml` at each package root; no package is named in the script.
  `rootfs` and `rootfs-geoclue` target `/` as `root:root` with sudo, `obs` and
  `opendeck` target `~` as the invoking user. Copied files are real files, so no
  edit is live on save — `task deploy:linux:system` covers the system packages,
  `task deploy:linux:user` the rest. A package's `post` commands run after its
  files land (`systemctl daemon-reload`, `udevadm control --reload`,
  `sysctl --system` for `rootfs`), for every selected package rather than only
  those that changed, because a run that installs a unit and then dies before
  reloading would otherwise leave the next run reporting nothing to do.
  Each is a `[[post]]` table: `run` is an argv list or a string for
  `shell -c` (`sh` by default), `sudo` overrides the package's, and `stdout`
  / `stderr` can be `"hide"`, which still prints with `-v` or on failure.
  `./install.py --dry-run` (or `task check`) reports what would change across
  every package, `-v` also lists what is already up to date and every command;
  bare `task` only lists tasks and copies nothing.
- **`rootfs`'s `post` switches docker to socket activation** where docker is
  installed: `docker.service` is ordered after `network-online.target`, so an
  enabled service holds `multi-user.target` and the desktop until the network
  is online. `docker.socket` starts the daemon on first use instead. Containers
  with a restart policy then come up on the first docker call, not at boot.
- **`./migrate.py` removes what past migrations left behind** (dangling stow
  links, stale system files, enablement of retired units, networkd on a
  NetworkManager host). It is a dry run by default; `./migrate.py -y` applies,
  and `task migrate` / `task migrate -- -y` run the same. It is not part of
  `task deploy:run`, so removing anything stays a deliberate step.
  Run it on each machine after pulling, and again when the script changes.
  Each chunk is a `Migration` subclass listed in `MIGRATIONS`;
  `./migrate.py --list` names them, `./migrate.py -y <name>` runs only those.
  A new kind of cleanup is a new subclass, not another step in an existing one.
  It never installs or removes packages: it prints the `yay` commands instead,
  for what the adopted `pacman/*.txt` lists are missing (a list counts once
  more than half of it is installed) and for removed packages still present.
- **What gets removed is data in `migrate.toml`**, validated by pydantic before
  anything runs, and checked again right before each `rm -rf`. A path must sit
  under `~`, `/etc` or `/usr/local`; it is refused when it is `/`, `~`, a
  shared directory such as `/etc` or `~/.config` (or an ancestor of one), auth
  or boot config (`/etc/pam.d`, `/etc/sudoers*`, `/etc/passwd`, `/etc/shadow`,
  `/etc/fstab`, `~/.ssh` and the like), inside the repo, reached through a
  symlinked parent that leads to any of those, relative, a glob, written with a
  leading `//`, or a whole `.wants`/`.requires` directory. Duplicates, a
  `[[system]]` path in `~` (and the reverse), unknown keys and a system unit
  the OS ships (`systemd-*`, `NetworkManager`, `sshd`, `greetd`, ...) stop the
  run too.
- **Every retirement records its cleanup in the same commit.** Neither stow,
  `install.py` nor yay deletes anything, so a removal that only edits the repo
  leaves every machine that already deployed it carrying the old copy. In
  `migrate.toml`, with a `reason` and the `date` it was recorded:
  - a stowed file removed or renamed: a `[[links]]` group
  - a file `install.py` copied under `/`: a `[[system]]` group
  - a unit that no longer ships: its name in `units.user`, or `units.system`
    for one `install.py` placed under `/etc/systemd/system` (its file also
    goes in a `[[system]]` group)
  - a package dropped from every `pacman/*.txt` list: `packages.removed`.
    Moving a package between lists is not a removal.

  Groups default to `stale = true`, which keeps a real file an app wrote under
  the same name; set `stale = false` only when nothing but this repo can ever
  own the path.
- **Only tracked files are installed**, because the file list is `git ls-files`
  over the package. A file written but never `git add`ed is skipped in silence
  and the run still reports success, since nothing failed — it just had nothing
  to copy. `--dirty` adds the untracked files on top via
  `git ls-files -o --exclude-standard`, so gitignored paths (the OpenDeck
  `settings/` credentials, `plugins/`) stay out either way, and an untracked
  symlink is rejected exactly as a tracked one is. Their mode comes off the
  executable bit on disk, git recording nothing else.
- **Two destination prefixes get extra care**, because a bad file there costs
  privilege escalation or every means of authenticating. Both are floors keyed
  on the destination path, not on a package, so a new `/`-targeted package
  cannot opt out of them by omitting a rule:
  - `/etc/sudoers.d/` is validated with `visudo -c -f` *before* anything is
    written, and a pathless `sudo visudo -c` runs after as the gate — `-f`
    checks syntax only, it does **not** check owner or mode. `sudoers.d/clamav`
    needs mode `0440`, which git cannot express, so it sits in that package's
    `modes` map.
  - `/etc/pam.d/` is placed by `install` to a temp name plus `mv -T`, not by
    `install` directly. `install` is unlink-then-create, and `/etc/pam.d/other`
    is `pam_deny` on all four stanzas, so a crash between the two would deny
    every login until repaired by hand.
- **A `.install.toml` path matching no file is an error**, not a silent
  no-op, and so is an unknown key or strategy name, or a mode that is not a
  four-digit octal string like `0440` or `4755`. The mistake this catches is
  the package-prefixed spelling (`rootfs/etc/sudoers.d/clamav` instead of
  `etc/sudoers.d/clamav`), which would install that file 0644 and skip its
  validation without a word. A package that declares `sudo` owns its files
  `root:root` unless it says otherwise.
- **All checks run before the first write**, across every selected package —
  config parse, git mode assert, sudoers validation, then the whole backup pass.
  A failure at any point leaves the system untouched, the same plan-then-abort
  behaviour stow has.
- Replaced files are backed up under `~/.local/state/dotfiles/install/<stamp>/`,
  keyed by `<package>/<path>` so two packages cannot clobber each other's copy,
  with a `manifest.json` recording each path's previous kind, mode, owner or
  symlink target.

