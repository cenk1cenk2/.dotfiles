#!/usr/bin/env -S sh -c 'd="$(dirname "$0")"; uv sync -q --project "$d" && exec "$d/.venv/bin/python" "$0" "$@"'
# vim: ft=python
"""Remove what past migrations left behind on this machine.

The 2026-08 migration retired the macOS target and the sway stack, and moved
rootfs/ off stow onto install.py. Neither stow nor install.py deletes
anything, so every machine that deployed the old layout still carries the
leftovers listed below. Run it on each machine after pulling; it has grown
past a single migration, so re-run it when this file changes rather than
deleting it after one pass.

Each piece of work is a `Migration` subclass listed in `MIGRATIONS`, run in
that order. Every one is idempotent: what is already done is reported as such
and skipped.

    ./cleanup.py                  show what every migration would do
    ./cleanup.py -y               do it
    ./cleanup.py -y networkd      run only the named migrations
    ./cleanup.py --list           name every migration
    ./cleanup.py -v               also list what is already done

Runs on the root project the trampoline syncs, which provisioning has `uv` for
by the time the dotfiles are deployed.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import click
from dotlib.cli import create_logger
from rich.console import Console
from rich.markup import escape

REPO = Path(__file__).resolve().parent
HOME = Path.home()
# Stow links into the main checkout, which is not REPO when this runs from a
# worktree.
REPOS = (REPO, HOME / ".dotfiles")
USER_UNITS = HOME / ".config/systemd/user"
FONTS = HOME / ".local/share/fonts"
# Directories that hold many owners' files: an entry may sit inside one, never
# be one.
CONTAINERS = tuple(
    Path(p).expanduser()
    for p in (
        "/boot",
        "/etc",
        "/etc/systemd",
        "/etc/systemd/system",
        "/usr",
        "/usr/local",
        "/usr/local/bin",
        "/usr/local/share",
        "/var",
        "~/.config",
        "~/.config/systemd/user",
        "~/.local",
        "~/.local/bin",
        "~/.local/share",
        FONTS,
    )
)


console = Console(stderr=True, highlight=False, soft_wrap=True)
log = logging.getLogger("cleanup")


@dataclass(frozen=True)
class Entry:
    path: Path
    # A safe entry is removed only while it is stow residue: a dangling link,
    # a link into this repo, or a directory holding nothing else. A real file
    # that shares the name is kept.
    safe: bool


def unconditional(*paths: str) -> list[Entry]:
    return [Entry(Path(p).expanduser(), False) for p in paths]


def stale(*paths: str) -> list[Entry]:
    return [Entry(Path(p).expanduser(), True) for p in paths]


class Context:
    """What every migration shares: the apply flag, verbosity and commands."""

    def __init__(self, apply: bool, verbose: bool) -> None:
        self.apply = apply
        self.verbose = verbose
        self.fonts_removed = False
        self.failures = 0
        # Commands printed for the operator to run, which this never does.
        self.manual = 0

    def run(
        self, *cmd: str, privileged: bool = False, check: bool = True
    ) -> subprocess.CompletedProcess[str]:
        argv = ["sudo", *cmd] if privileged else list(cmd)
        log.debug("spawn: %s", " ".join(argv))
        done = subprocess.run(
            argv, check=False, capture_output=True, text=True, timeout=120
        )
        stderr = done.stderr.strip()
        if check and done.returncode != 0:
            log.error("failed: %s: %s", " ".join(argv), stderr or done.returncode)
            done.check_returncode()
        if stderr:
            log.debug("%s stderr: %s", argv[0], stderr)
        return done

    def systemctl(self, *args: str) -> subprocess.CompletedProcess[str]:
        return self.run("systemctl", *args, check=False)


class Migration:
    """One idempotent chunk of cleanup.

    A subclass names itself, describes itself in `title`, and implements
    `migrate`, recording each item through `change`, `settled`, `kept` or
    `note`. The base class turns those into a summary line plus the items worth
    reading: what changes, what was kept and why, and with -v the rest.
    """

    name = ""
    title = ""

    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx
        self.changes: list[str] = []
        self.settled_items: list[str] = []
        self.kept_items: list[str] = []
        self.notes: list[str] = []

    def migrate(self) -> None:
        raise NotImplementedError(f"{type(self).__name__} does not implement migrate")

    def change(
        self,
        what: str,
        action: list[str],
        privileged: bool = False,
        check: bool = True,
    ) -> None:
        """Record one change, and make it when applying. With `check` off a
        failure is noted and the run goes on rather than aborting."""
        if self.ctx.apply:
            done = self.ctx.run(*action, privileged=privileged, check=check)
            if done.returncode != 0:
                detail = done.stderr.strip() or f"exit {done.returncode}"
                self.note(f"[red]failed:[/] {escape(what)}: {escape(detail)}")
                self.ctx.failures += 1
                return
        self.changes.append(what)

    def settled(self, what: str) -> None:
        self.settled_items.append(what)

    def kept(self, what: str) -> None:
        self.kept_items.append(what)

    def note(self, what: str) -> None:
        self.notes.append(what)

    def report(self) -> int:
        colour = "green" if self.ctx.apply else "yellow"
        verb = "done" if self.ctx.apply else "pending"
        parts = []
        if self.changes:
            parts.append(f"[{colour}]{len(self.changes)} {verb}[/]")
        if self.kept_items:
            parts.append(f"{len(self.kept_items)} kept")
        if self.settled_items:
            parts.append(f"[dim]{len(self.settled_items)} already done[/]")
        quiet = "see below" if self.notes else "nothing to do"
        summary = ", ".join(parts) or f"[dim]{quiet}[/]"

        console.print(f"[bold]{self.title:<42}[/] {summary}")
        marker = "+" if self.ctx.apply else "~"
        for item in self.changes:
            console.print(f"    [{colour}]{marker}[/] {escape(item)}")
        for item in self.kept_items:
            console.print(f"    [dim]=[/] kept: {escape(item)}")
        for item in self.notes:
            console.print(f"    {item}")
        if self.ctx.verbose:
            for item in self.settled_items:
                console.print(f"      [dim]{escape(item)}[/]")

        return len(self.changes)


class Paths(Migration):
    """Remove a list of paths; already-gone ones are settled."""

    entries: tuple[Entry, ...] = ()
    privileged = False

    def migrate(self) -> None:
        for entry in self.entries:
            path = entry.path
            if refused := self.refuse(path):
                raise SystemExit(f"{self.name}: refusing to remove {path}: {refused}")
            if not path.exists() and not path.is_symlink():
                self.settled(f"gone: {path}")
            elif entry.safe and not self.residue(path):
                self.kept(f"{path} (a real file, not stow residue)")
            else:
                self.change(
                    f"remove {path}",
                    ["rm", "-rf", "--", str(path)],
                    privileged=self.privileged,
                )
                self.ctx.fonts_removed |= path.is_relative_to(FONTS)

    @staticmethod
    def refuse(path: Path) -> str | None:
        """Why an entry must never be removed, or None. These drive `rm -rf`,
        so a truncated path must not take a whole tree with it."""
        if not path.is_absolute() or ".." in path.parts:
            return "not an absolute, normalised path"
        if any(c in str(path) for c in "*?["):
            return "a glob, not a path"
        if path.is_relative_to(Path("/etc/pam.d")) or path.is_relative_to(
            Path("/etc/sudoers.d")
        ):
            return "authentication config is never removed here"
        if any(path.is_relative_to(repo) for repo in REPOS):
            return "inside the repo, which git owns"
        protected = (Path("/"), HOME, *CONTAINERS)
        if any(path == p or p.is_relative_to(path) for p in protected):
            return "a protected directory or one of its ancestors"
        return None

    def residue(self, path: Path) -> bool:
        if path.is_symlink():
            target = Path(os.path.normpath(path.parent / os.readlink(path)))
            return not path.exists() or any(target.is_relative_to(r) for r in REPOS)
        if path.is_dir():
            return all(self.residue(child) for child in path.iterdir())

        return False


class RetiredLinks(Paths):
    """Deployed symlinks whose package no longer exists in the repo."""

    name = "retired-links"
    title = "Retired symlinks in ~"
    entries = (
        # sway and its helpers
        *unconditional(
            "~/.config/sway",
            "~/.config/swaylock",
            "~/.config/swayr",
            "~/.config/sworkstyle",
            "~/.config/pacman/sway.txt",
            "~/.config/uwsm/env-sway",
            "~/.config/waybar/sway.jsonc",
            "~/.config/xdg-desktop-portal/sway-portals.conf",
            "~/.config/systemd/user/autotiling-rs.service",
            "~/.config/systemd/user/swayidle.service",
            "~/.config/systemd/user/swayrd.service",
            "~/.config/systemd/user/sworkstyle.service",
            "~/.config/systemd/user/wl-gammarelay-rs.service",
            "~/.config/systemd/user/waybar@sway.service.d",
        ),
        # retired earlier in the same migration. NOT ~/.config/google-chrome --
        # the repo's symlinks under it are already gone, but the directory holds
        # native-messaging manifests written by Bitwarden, Claude and Granted.
        *unconditional(
            "~/.config/chrome-flags.conf",
            "~/.config/systemd/user/dex.service",
        ),
        # mako, replaced by swaync
        *unconditional("~/.config/mako"),
        # lib modules that moved into the shared dotlib package. stow never removes
        # a link whose source left the repo, so these dangle after the migration.
        # notify.py already dangles, from commit 035fae7.
        *unconditional(
            "~/.config/hypr/scripts/lib/cli.py",
            "~/.config/hypr/scripts/lib/notify.py",
            "~/.config/wayland/scripts/lib/cli.py",
            "~/.config/wayland/scripts/lib/desktop.py",
            "~/.config/wayland/scripts/lib/notify.py",
            "~/.local/bin/lib",
        ),
        # hyprctl briefly lived in dotlib before moving back to the hyprland
        # project, so a machine that deployed in between has this dangling.
        *unconditional("~/.config/wayland/lib/src/dotlib/hyprctl.py"),
        # Older removals whose deployed links were never cleaned. ai.lua went in
        # bd349de, speech.md in a208651; config.yaml.new was never tracked at all,
        # so it is a stray a hyprpilot run left behind.
        *unconditional(
            "~/.config/hypr/modes/ai.lua",
            "~/.config/wayland/scripts/speech.md",
            "~/.config/hyprpilot/config.yaml.new",
        ),
        # the kitty platform split collapsed to a single globinclude
        *unconditional(
            "~/.config/kitty/linux.conf",
            "~/.config/kitty/macos.conf",
        ),
        # hyprwhspr, replaced by speech.py's own capture. Its unit file and state
        # are real files its installer wrote, not stow links, so removing the
        # package leaves them. Uninstall `hyprwhspr` from the AUR separately.
        *unconditional(
            "~/.config/hyprwhspr",
            "~/.config/systemd/user/hyprwhspr.service",
            "~/.config/systemd/user/hyprwhspr.service.d",
            "~/.local/share/hyprwhspr",
            "~/.local/state/hyprwhspr",
        ),
        # playerctl-waybar, replaced by waybar's native mpris module. It only
        # poked RTMIN+5 on spotify metadata changes; mpris is D-Bus driven.
        *unconditional("~/.config/systemd/user/playerctl-waybar.service"),
        # Links whose repo sources were removed after the migration, found
        # dangling on emanet 2026-10-29. Not removed unconditionally: some of
        # these names are ones an app may write itself.
        #
        # the sway session units and the audio idle inhibitor
        *stale(
            "~/.config/systemd/user/sway-session.service",
            "~/.config/systemd/user/sway-session.target",
            "~/.config/systemd/user/sway-audio-idle-inhibit.service",
        ),
        # hyprland's session units, replaced by uwsm, and the drop-ins of the
        # ydotool and hyprpilot units that no longer ship
        *stale(
            "~/.config/systemd/user/hyprland-session.service",
            "~/.config/systemd/user/hyprland-session.target",
            "~/.config/systemd/user/ydotool.service.d",
            "~/.config/systemd/user/hyprpilot.service.d",
        ),
        # the termfilechooser scripts and the opencode tui/notify files, now
        # carried by other packages or dropped
        *stale(
            "~/.config/xdg-desktop-portal-termfilechooser/ranger.sh",
            "~/.config/xdg-desktop-portal-termfilechooser/common.sh",
            "~/.config/opencode-kilic/tui.json",
            "~/.config/opencode-kilic/plugins/notify.js",
            "~/.config/opencode-laravel/tui.json",
            "~/.config/opencode-laravel/plugins/notify.js",
        ),
        # the wayland lib modules that moved into dotlib along with the rest
        *stale(
            "~/.config/wayland/scripts/lib/enrich.py",
            "~/.config/wayland/scripts/lib/waybar.py",
        ),
        # a DaVinci Resolve launcher and the Consolas ligature font, both dropped
        *stale(
            "~/.local/share/applications/DaVinciResolve.desktop",
            "~/.local/share/fonts/TTF/Consolasligaturizedv3.ttf",
            "~/.local/share/fonts/TTF/Consolasligaturizedv3-Bold.ttf",
            "~/.local/share/fonts/TTF/Consolasligaturizedv3-Italic.ttf",
            "~/.local/share/fonts/TTF/Consolasligaturizedv3-BoldItalic.ttf",
        ),
        # input-remapper's own xdg autostart entry already runs the autoload
        *stale("~/.config/systemd/user/input-remapper-autoload.service"),
        # grimshot.sh, replaced by screenshot.py
        *stale("~/.config/hypr/scripts/grimshot.sh"),
        # install-plugins.sh, an empty hyprpm list nothing ran any more
        *stale("~/.config/hypr/scripts/install-plugins.sh"),
        # switch-window.py and steal-window.py, merged into window.py
        *stale(
            "~/.config/hypr/scripts/switch-window.py",
            "~/.config/hypr/scripts/steal-window.py",
        ),
        # a stow run from the wrong directory linked playerctl-waybar.service
        # under ~/systemd instead of ~/.config/systemd/user
        *stale("~/systemd"),
    )


class SystemLeftovers(Paths):
    """Real files install.py had already copied, so removing the source left
    them behind. The sway entries still show sway in the greeter, pointing at a
    binary that is no longer installed."""

    name = "system-files"
    title = "Leftover system files (sudo)"
    privileged = True
    entries = (
        *unconditional(
            "/usr/local/share/wayland-sessions/sway-amd-uwsm.desktop",
            "/usr/local/share/wayland-sessions/sway-nvidia-uwsm.desktop",
            "/etc/systemd/system/sysctl-dotfiles.service",
            "/etc/tlp.conf.pacsave",
            "/usr/local/bin/__pycache__",
            # jumpy moved to ~/.local/bin. Remove ONLY after home-assistant!69
            # merges -- until then this is what makes the old bare `jumpy` over
            # ssh keep working.
            "/usr/local/bin/jumpy",
        ),
        # links from the stow-based rootfs, dangling since it moved to install.py
        *stale(
            "/etc/systemd/user/sway-session.service",
            "/etc/systemd/user/sway-session.target",
            "/etc/udev/scripts/wayland-notify-send.sh",
        ),
    )


class GeoclueRename(Migration):
    """The .wants symlinks still pointed at the pre-rename repo path, so the
    units stayed enabled only until the next daemon-reload. Deleting them would
    disable a working timer; reenable repoints them at the real unit file in
    /etc."""

    name = "geoclue"
    title = "Geoclue enablement after rename"
    units = ("geo-timezone.timer", "geo-timezone.service", "geoclue-agent.service")

    def migrate(self) -> None:
        for unit in self.units:
            if self.ctx.systemctl("cat", unit).returncode != 0:
                self.settled(f"not installed: {unit}")
            elif not (targets := self.targets(unit)):
                self.settled(f"not enabled: {unit}")
            elif any(
                not t.exists() or any(t.is_relative_to(repo) for repo in REPOS)
                for t in targets
            ):
                self.change(
                    f"re-enable {unit}",
                    ["systemctl", "reenable", unit],
                    privileged=True,
                    check=False,
                )
            else:
                self.settled(f"enabled from /etc: {unit}")

    def targets(self, unit: str) -> list[Path]:
        """Where each of the unit's .wants links resolves, dangling or not."""
        return [
            Path(os.path.normpath(link.parent / os.readlink(link)))
            for link in Path("/etc/systemd/system").glob(f"*.wants/{unit}")
            if link.is_symlink()
        ]


class RetiredUnits(Migration):
    """Enablement links of units that no longer ship. They live in .wants and
    .requires directories outside any package, so they outlive the unit."""

    units: tuple[str, ...] = ()
    root = USER_UNITS
    privileged = False

    def migrate(self) -> None:
        # NOTE: `systemctl disable` on a unit whose file is a symlink ("linked"
        # state) removes the unit file too, not just the enablement, and on a
        # unit whose file is already gone it may refuse. Only the links are
        # wanted here, so remove those directly instead.
        for unit in self.units:
            links = [
                Path(root) / unit
                for root, dirs, files in os.walk(self.root)
                if root.endswith((".wants", ".requires")) and unit in (*dirs, *files)
            ]
            if not links:
                self.settled(f"not enabled: {unit}")
            for link in links:
                self.change(
                    f"remove enablement {link}",
                    ["rm", "-f", "--", str(link)],
                    privileged=self.privileged,
                )


class RetiredUserUnits(RetiredUnits):
    """waybar@sway and hyprwhspr: their packages are gone. tailscale-systray
    moved into hyprland's autostart list, so leaving it enabled means two
    mechanisms start the same unit. hyprpilot was removed."""

    name = "retired-user-units"
    title = "Enablement of retired user units"
    units = (
        "waybar@sway.service",
        "tailscale-systray.service",
        "hyprwhspr.service",
        "hyprpilot.service",
    )


class RetiredSystemUnits(RetiredUnits):
    """System units install.py placed under /etc/systemd/system that no longer
    ship. Their unit files are removed through SystemLeftovers."""

    name = "retired-system-units"
    title = "Enablement of retired system units (sudo)"
    root = Path("/etc/systemd/system")
    privileged = True


class Networkd(Migration):
    """With NetworkManager enabled, systemd-networkd-wait-online waits for
    interfaces networkd does not manage and times out after 2 minutes, which
    holds up boot through docker.service -> network-online.target.
    NetworkManager owns the interfaces, so networkd's per-interface files are
    stale as well."""

    name = "networkd"
    title = "systemd-networkd on a NetworkManager host"
    units = (
        "systemd-networkd.service",
        "systemd-networkd.socket",
        "systemd-networkd-wait-online.service",
    )
    files = unconditional(
        *(
            f"/etc/systemd/network/20-{name}.network"
            for name in ("ethernet", "wlan", "wwan")
        )
    )

    def migrate(self) -> None:
        if self.ctx.systemctl("is-enabled", "NetworkManager.service").returncode != 0:
            self.note("NetworkManager is not enabled here, networkd left alone")
            return

        # One call for all of them: stopped one at a time, the socket could
        # start the service again between the two.
        running = []
        for unit in self.units:
            state = self.ctx.systemctl("is-enabled", unit).stdout.strip()
            active = self.ctx.systemctl("is-active", unit).returncode == 0
            if state in ("disabled", "masked") and not active:
                self.settled(f"disabled: {unit}")
            else:
                running.append(unit)
        if running:
            self.change(
                f"disable and stop {', '.join(running)}",
                ["systemctl", "disable", "--now", *running],
                privileged=True,
            )

        wait = self.units[2]
        if self.ctx.systemctl("is-enabled", wait).stdout.strip() == "masked":
            self.settled(f"masked: {wait}")
        else:
            self.change(f"mask {wait}", ["systemctl", "mask", wait], privileged=True)

        for entry in self.files:
            if entry.path.exists() or entry.path.is_symlink():
                self.change(
                    f"remove {entry.path}",
                    ["rm", "-rf", "--", str(entry.path)],
                    privileged=True,
                )
            else:
                self.settled(f"gone: {entry.path}")


class PackageLists(Migration):
    """Print the yay commands that bring this machine in line with the lists.
    Report only: package changes are never applied here."""

    name = "packages"
    title = "Packages against the pacman lists"
    lists = REPO / "pacman/.config/pacman"
    # A list counts as this machine's once more than this share of it is
    # installed, so the GPU and gaming lists apply only where they were adopted.
    adopted_share = 0.5
    # Packages dropped from the lists. Dropping a name only stops new installs;
    # machines that already have it keep it until removed by hand.
    removed = lists / "removed.log"

    def migrate(self) -> None:
        if not self.ctx.run("which", "pacman", check=False).stdout:
            self.note("no pacman here, skipped")
            return

        install: list[str] = []
        adopted, missing_by_list, skipped = [], [], []
        for path in sorted(self.lists.glob("*.txt")):
            listed = [
                line.strip()
                for line in path.read_text().splitlines()
                if line.strip() and not line.lstrip().startswith("#")
            ]
            # pacman -T prints what is not satisfied, so a package provided
            # under another name (a -git build) counts as installed.
            missing = self.ctx.run("pacman", "-T", *listed, check=False).stdout.split()
            if len(listed) - len(missing) <= len(listed) * self.adopted_share:
                skipped.append(path.stem)
                continue
            adopted.append(path.stem)
            if missing:
                missing_by_list.append(f"{path.stem} {len(missing)}")
            install.extend(p for p in missing if p not in install)

        installed = set(self.ctx.run("pacman", "-Qq").stdout.split())
        remove = [p for p in self.removed.read_text().split() if p in installed]

        if install:
            self.note(f"run: yay -S --needed {' '.join(install)}")
            self.ctx.manual += 1
            self.note(f"[dim]missing per list: {', '.join(missing_by_list)}[/]")
        if remove:
            self.note(f"run: yay -Rns {' '.join(remove)}")
            self.ctx.manual += 1
        if not install and not remove:
            self.settled("packages match the lists")
        self.note(
            f"[dim]adopted: {', '.join(adopted)}; not adopted: {', '.join(skipped)}[/]"
        )


MIGRATIONS: tuple[type[Migration], ...] = (
    RetiredLinks,
    SystemLeftovers,
    GeoclueRename,
    RetiredUserUnits,
    RetiredSystemUnits,
    Networkd,
    PackageLists,
)


class Cleanup:
    """Owns the CLI: select the migrations, run them in order, summarise."""

    @click.command(context_settings={"help_option_names": ["-h", "--help"]})
    @click.argument("migrations", nargs=-1, metavar="[MIGRATION]...")
    @click.option(
        "-y", "--yes", is_flag=True, help="Apply the changes. Default: show them."
    )
    @click.option(
        "-v", "--verbose", is_flag=True, help="Also list what is already done."
    )
    @click.option("--list", "listing", is_flag=True, help="Name every migration.")
    def cli(migrations: tuple[str, ...], yes: bool, verbose: bool, listing: bool):
        """Remove what past migrations left behind on this machine."""
        create_logger(verbose)
        by_name = {migration.name: migration for migration in MIGRATIONS}
        if listing:
            for migration in MIGRATIONS:
                console.print(f"{migration.name:<22} {migration.title}")
            return
        unknown = [name for name in migrations if name not in by_name]
        if unknown:
            raise click.BadParameter(
                f"{', '.join(unknown)} (known: {', '.join(by_name)})",
                param_hint="MIGRATION",
            )

        ctx = Context(yes, verbose)
        selected = [m for m in MIGRATIONS if not migrations or m.name in migrations]
        console.print("[bold]cleanup[/]" + ("" if ctx.apply else "[dim] (dry run)[/]"))
        console.print()
        changes = 0
        for migration in selected:
            step = migration(ctx)
            # Reported even when a change aborts the run, so what already
            # happened is on screen above the traceback.
            try:
                step.migrate()
            finally:
                changes += step.report()

        console.print()
        manual = (
            f" [yellow]{ctx.manual} package command(s) above to run by hand.[/]"
            if ctx.manual
            else ""
        )
        if not ctx.apply:
            if changes:
                console.print(
                    f"[yellow]{changes} change(s) pending.[/] Re-run with -y to apply."
                    + manual
                )
            else:
                console.print("[green]No cleanup pending.[/]" + manual)
            return

        if changes:
            ctx.run("systemctl", "--user", "daemon-reload")
            ctx.run("systemctl", "daemon-reload", privileged=True)
            if ctx.fonts_removed:
                ctx.run("fc-cache", "-f")
        if ctx.failures:
            console.print(
                f"[red]{ctx.failures} change(s) failed, see above.[/] "
                f"{changes} applied."
            )
            sys.exit(1)
        if changes:
            console.print(
                f"[green]{changes} change(s) applied.[/] Now run: task deploy:linux"
                + manual
            )
        else:
            console.print("[green]Nothing needed changing.[/]" + manual)


if __name__ == "__main__":
    sys.exit(Cleanup.cli())
