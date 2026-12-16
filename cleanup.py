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

Stdlib only, on the root project the trampoline syncs (no dependencies), so
the venv it creates is empty.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent
HOME = Path.home()
# Stow links into the main checkout, which is not REPO when this runs from a
# worktree.
REPOS = (REPO, HOME / ".dotfiles")
USER_UNITS = HOME / ".config/systemd/user"
FONTS = HOME / ".local/share/fonts"


class Style:
    """ANSI styling, only when stderr is a terminal and NO_COLOR is unset."""

    enabled = sys.stderr.isatty() and "NO_COLOR" not in os.environ

    @classmethod
    def wrap(cls, code: str, text: str) -> str:
        return f"\033[{code}m{text}\033[0m" if cls.enabled else text

    @classmethod
    def bold(cls, text: str) -> str:
        return cls.wrap("1", text)

    @classmethod
    def dim(cls, text: str) -> str:
        return cls.wrap("2", text)

    @classmethod
    def green(cls, text: str) -> str:
        return cls.wrap("32", text)

    @classmethod
    def yellow(cls, text: str) -> str:
        return cls.wrap("33", text)

    @classmethod
    def red(cls, text: str) -> str:
        return cls.wrap("31", text)


def say(text: str = "") -> None:
    print(text, file=sys.stderr)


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
        # Commands are printed with the migration that ran them, after its
        # summary line, rather than as they happen.
        self.commands: list[str] = []

    def run(
        self, *cmd: str, privileged: bool = False, check: bool = True
    ) -> subprocess.CompletedProcess[str]:
        argv = ["sudo", *cmd] if privileged else list(cmd)
        self.commands.append(" ".join(argv))
        return subprocess.run(
            argv, check=check, capture_output=True, text=True, timeout=120
        )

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

    def change(self, what: str, action: list[str], privileged: bool = False) -> None:
        """Record one change, and make it when applying."""
        if self.ctx.apply:
            self.ctx.run(*action, privileged=privileged)
        self.changes.append(what)

    def settled(self, what: str) -> None:
        self.settled_items.append(what)

    def kept(self, what: str) -> None:
        self.kept_items.append(what)

    def note(self, what: str) -> None:
        self.notes.append(what)

    def report(self) -> int:
        verb = "done" if self.ctx.apply else "pending"
        parts = []
        if self.changes:
            colour = Style.green if self.ctx.apply else Style.yellow
            parts.append(colour(f"{len(self.changes)} {verb}"))
        if self.kept_items:
            parts.append(f"{len(self.kept_items)} kept")
        if self.settled_items:
            parts.append(Style.dim(f"{len(self.settled_items)} already done"))
        quiet = "see below" if self.notes else "nothing to do"
        summary = ", ".join(parts) or Style.dim(quiet)

        # Padded before styling: the escape codes would count toward the width.
        say(f"{Style.bold(f'{self.title:<42}')} {summary}")
        marker = Style.green("+") if self.ctx.apply else Style.yellow("~")
        for item in self.changes:
            say(f"    {marker} {item}")
        for item in self.kept_items:
            say(f"    {Style.dim('=')} kept: {item}")
        for item in self.notes:
            say(f"    {item}")
        if self.ctx.verbose:
            for item in self.settled_items:
                say(Style.dim(f"      {item}"))
            for command in self.ctx.commands:
                say(Style.dim(f"      $ {command}"))
        self.ctx.commands.clear()

        return len(self.changes)


class Paths(Migration):
    """Remove a list of paths; already-gone ones are settled."""

    entries: tuple[Entry, ...] = ()
    privileged = False

    def migrate(self) -> None:
        for entry in self.entries:
            path = entry.path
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
            elif self.into_repo(unit):
                self.change(
                    f"re-enable {unit}",
                    ["systemctl", "reenable", unit],
                    privileged=True,
                )
            else:
                self.settled(f"enabled from /etc: {unit}")

    def into_repo(self, unit: str) -> bool:
        links = Path("/etc/systemd/system").glob(f"*.wants/{unit}")
        return any(
            Path(os.readlink(link)).is_relative_to(repo)
            for link in links
            if link.is_symlink()
            for repo in REPOS
        )


class RetiredUnits(Migration):
    """waybar@sway and hyprwhspr: their packages are gone, but .wants lives
    outside the package so the enablement survived. tailscale-systray moved
    into hyprland's autostart list, so leaving it enabled means two mechanisms
    start the same unit. hyprpilot was removed."""

    name = "retired-units"
    title = "Enablement of retired user units"
    units = (
        "waybar@sway.service",
        "tailscale-systray.service",
        "hyprwhspr.service",
        "hyprpilot.service",
    )

    def migrate(self) -> None:
        # NOTE: `systemctl --user disable` on a unit whose file is a stow
        # symlink ("linked" state) removes the unit file too, not just the
        # .wants link. Only the .wants link is wanted here, so remove that
        # directly instead.
        for unit in self.units:
            links = [
                Path(root) / unit
                for root, dirs, files in os.walk(USER_UNITS)
                if root.endswith(".wants") and unit in (*dirs, *files)
            ]
            if not links:
                self.settled(f"not enabled: {unit}")
            for link in links:
                self.change(f"remove enablement {link}", ["rm", "-f", "--", str(link)])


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

        for unit in self.units:
            state = self.ctx.systemctl("is-enabled", unit).stdout.strip()
            active = self.ctx.systemctl("is-active", unit).returncode == 0
            if state in ("disabled", "masked") and not active:
                self.settled(f"disabled: {unit}")
            else:
                self.change(
                    f"disable and stop {unit}",
                    ["systemctl", "disable", "--now", unit],
                    privileged=True,
                )

        wait = self.units[2]
        if self.ctx.systemctl("is-enabled", wait).stdout.strip() == "masked":
            self.settled(f"masked: {wait}")
        else:
            self.change(f"mask {wait}", ["systemctl", "mask", wait], privileged=True)

        for entry in self.files:
            if entry.path.exists():
                self.change(
                    f"remove {entry.path}",
                    ["rm", "-f", "--", str(entry.path)],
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
            self.note(Style.dim(f"missing per list: {', '.join(missing_by_list)}"))
        if remove:
            self.note(f"run: yay -Rns {' '.join(remove)}")
        if not install and not remove:
            self.settled("packages match the lists")
        self.note(
            Style.dim(
                f"adopted: {', '.join(adopted)}; not adopted: {', '.join(skipped)}"
            )
        )


MIGRATIONS: tuple[type[Migration], ...] = (
    RetiredLinks,
    SystemLeftovers,
    GeoclueRename,
    RetiredUnits,
    Networkd,
    PackageLists,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "migrations",
        nargs="*",
        metavar="MIGRATION",
        help="Run only these. Default: every migration, in order.",
    )
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="Apply the changes. Default: show them and change nothing.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Also list what is already done, and the commands run.",
    )
    parser.add_argument("--list", action="store_true", help="Name every migration.")
    args = parser.parse_args()

    by_name = {migration.name: migration for migration in MIGRATIONS}
    if args.list:
        for migration in MIGRATIONS:
            say(f"{migration.name:<15} {migration.title}")
        return 0
    unknown = [name for name in args.migrations if name not in by_name]
    if unknown:
        say(Style.red(f"error: unknown migration: {', '.join(unknown)}"))
        say(f"known: {', '.join(by_name)}")
        return 2

    ctx = Context(args.yes, args.verbose)
    selected = [by_name[name] for name in args.migrations] or list(MIGRATIONS)
    say(Style.bold("cleanup") + ("" if ctx.apply else Style.dim(" (dry run)")))
    say()
    changes = 0
    for migration in selected:
        step = migration(ctx)
        step.migrate()
        changes += step.report()

    say()
    if not ctx.apply:
        if changes:
            say(
                Style.yellow(f"{changes} change(s) pending.")
                + " Re-run with -y to apply."
            )
        else:
            say(Style.green("No cleanup pending."))
        return 0

    ctx.run("systemctl", "--user", "daemon-reload")
    ctx.run("systemctl", "daemon-reload", privileged=True)
    if ctx.fonts_removed:
        ctx.run("fc-cache", "-f")
    say(Style.green(f"{changes} change(s) applied.") + " Now run: task deploy:linux")

    return 0


if __name__ == "__main__":
    sys.exit(main())
