#!/usr/bin/env -S sh -c 'd="$(dirname "$0")"; uv sync -q --locked --project "$d" && exec "$d/.venv/bin/python" "$0" "$@"'
# vim: ft=python
"""Remove what past migrations left behind on this machine.

The 2026-08 migration retired the macOS target and the sway stack, and moved
rootfs/ off stow onto install.py. Neither stow nor install.py deletes
anything, so every machine that deployed the old layout still carries the
leftovers listed in migrate.toml. Run it on each machine after pulling, and
again when this file or migrate.toml changes.

Each piece of work is a `Migration` subclass listed in `MIGRATIONS`, run in
that order. Every one is idempotent: what is already done is reported as such
and skipped. What the list migrations remove is data, in `migrate.toml`; this
file holds only the logic.

    ./migrate.py                  show what every migration would do
    ./migrate.py -y               do it
    ./migrate.py -y networkd      run only the named migrations
    ./migrate.py --list           name every migration
    ./migrate.py -v               also list what is already done

`task migrate` runs it too, `task migrate -- -y` to apply.

Runs on the root project the trampoline syncs, which provisioning has `uv` for
by the time the dotfiles are deployed.
"""

from __future__ import annotations

import logging
import os
import shlex
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Annotated, Self

import click
from dotlib.cli import attention, create_logger
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    Strict,
    StrictBool,
    StrictStr,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)
from rich.console import Console
from rich.markup import escape
from rich.table import Table

REPO = Path(__file__).resolve().parent
CONFIG = REPO / "migrate.toml"
HOME = Path.home()
# Stow links into the main checkout, which is not REPO when this runs from a
# worktree.
REPOS = (REPO, HOME / ".dotfiles")
USER_UNITS = HOME / ".config/systemd/user"
FONTS = HOME / ".local/share/fonts"
# The only trees an entry may sit in: what stow deploys and what install.py
# copies. With CRITICAL and CONTAINERS below this catches truncated and
# mistyped paths; it cannot tell a wrong entry from a right one, so every
# entry still needs review.
ROOTS = (HOME, Path("/etc"), Path("/usr/local"))
# Directories that hold many owners' files: an entry may sit inside one, never
# be one or an ancestor of one.
CONTAINERS = tuple(
    Path(p).expanduser()
    for p in (
        "/etc",
        "/etc/systemd",
        "/etc/systemd/system",
        "/etc/systemd/user",
        "/etc/systemd/network",
        "/etc/NetworkManager",
        "/etc/udev",
        "/etc/udev/rules.d",
        "/usr/local",
        "/usr/local/bin",
        "/usr/local/lib",
        "/usr/local/share",
        "~/.config",
        "~/.config/systemd/user",
        "~/.local",
        "~/.local/bin",
        "~/.local/share",
        "~/.local/state",
        FONTS,
    )
)
# Never removed, nor anything under them: losing one costs logins, sudo or
# boot.
CRITICAL = tuple(
    Path(p).expanduser()
    for p in (
        "/etc/pam.d",
        "/etc/sudoers",
        "/etc/sudoers.d",
        "/etc/security",
        "/etc/passwd",
        "/etc/shadow",
        "/etc/group",
        "/etc/gshadow",
        "/etc/fstab",
        "/etc/crypttab",
        "/etc/mkinitcpio.conf",
        "/etc/mkinitcpio.d",
        "~/.ssh",
        "~/.gnupg",
        "/etc/ssh",
        "/etc/nsswitch.conf",
        "/etc/login.defs",
        "/etc/pam.conf",
        "/etc/sudo.conf",
        "/etc/greetd",
        "/etc/NetworkManager/system-connections",
        "/etc/mkinitcpio.conf.d",
        "/etc/kernel",
        "/etc/cmdline.d",
        "/etc/ld.so.cache",
        "/etc/machine-id",
        "/etc/passwd-",
        "/etc/shadow-",
        "/etc/systemd/system/default.target",
        "/etc/systemd/system/display-manager.service",
    )
)


console = Console(stderr=True, highlight=False, soft_wrap=True)


def outcome(colour: str, text: str) -> None:
    """The closing rule: green done, yellow pending, red failed."""
    console.print()
    console.rule(f"[bold {colour}]{escape(text)}[/]")


log = logging.getLogger("migrate")


@dataclass(frozen=True)
class Entry:
    path: Path
    # A safe entry is removed only while it is stow residue: a dangling link,
    # a link into this repo, or a directory holding nothing else. A real file
    # that shares the name is kept.
    safe: bool
    since: date | None = None

    @property
    def age(self) -> str:
        """How long the cleanup has been recorded, so an old entry every
        machine has settled can be dropped."""
        return f" (since {self.since})" if self.since else ""


def refusal(path: Path) -> str | None:
    """Why a path must never be removed, or None. Entries drive `rm -rf`, so a
    truncated path must not take a whole tree with it."""
    # pathlib keeps a leading `//` (POSIX leaves its meaning open), so `//etc`
    # would otherwise compare unequal to `/etc` and slip past every check.
    if str(path).startswith("//"):
        return "starts with //"
    if not path.is_absolute() or ".." in path.parts:
        return "not an absolute, normalised path"
    if any(c in str(path) for c in "*?["):
        return "a glob, not a path"
    if path.name.endswith((".wants", ".requires")):
        return "a whole enablement directory"
    if path.parent.name.endswith((".wants", ".requires")):
        return "an enablement link; list the unit under [units] instead"
    # The leaf stays as written, since a stow link resolves into the repo by
    # design; a symlinked parent is followed, so a path cannot reach somewhere
    # else through one.
    for candidate in (path, path.parent.resolve() / path.name):
        if not any(candidate.is_relative_to(root) for root in ROOTS):
            return f"outside {', '.join(map(str, ROOTS))}"
        if any(candidate.is_relative_to(c) for c in CRITICAL):
            return "authentication or boot config is never removed here"
        if any(candidate.is_relative_to(repo) for repo in REPOS):
            return "inside the repo, which git owns"
        protected = (Path("/"), HOME, *CONTAINERS, *CRITICAL, *REPOS)
        if any(candidate == p or p.is_relative_to(candidate) for p in protected):
            return "a protected directory or one of its ancestors"
    return None


def expand(raw: str) -> Path:
    """`~` expanded, or a ValueError pydantic reports like any other."""
    try:
        return Path(raw).expanduser()
    except RuntimeError as err:
        raise ValueError(f"{raw}: {err}") from None


NonEmpty = Annotated[StrictStr, StringConstraints(min_length=1)]
# A TOML date, unquoted: `date = 2026-10-29`. Named apart from `date`, which a
# field of that name would shadow inside its model.
Day = Annotated[date, Strict()]
Unit = Annotated[StrictStr, StringConstraints(pattern=r"^[^/\s]+\.[a-z]+$")]
VENDOR_UNITS = Path("/usr/lib/systemd/system")
ESSENTIAL = (
    "systemd-",
    "dbus",
    "getty",
    "greetd",
    "display-manager",
    "sshd",
    "NetworkManager",
    "polkit",
    "udev",
    "iwd",
    "wpa_supplicant",
    "nftables",
    "iptables",
    "default.target",
    "multi-user.target",
    "graphical.target",
)
Package = Annotated[StrictStr, StringConstraints(pattern=r"^[a-z0-9@._+-]+$")]


class Group(BaseModel):
    """One `[[links]]` or `[[system]]` table: paths retired for one reason."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    reason: NonEmpty
    date: Day | None = None
    stale: StrictBool = True
    paths: Annotated[list[NonEmpty], Field(min_length=1)]

    @field_validator("paths")
    @classmethod
    def guarded(cls, paths: list[str]) -> list[str]:
        for raw in paths:
            if why := refusal(expand(raw)):
                raise ValueError(f"{raw}: {why}")
        return paths

    def entries(self) -> list[Entry]:
        return [Entry(expand(p), self.stale, self.date) for p in self.paths]


class Units(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    user: list[Unit] = []
    system: list[Unit] = []

    @field_validator("system")
    @classmethod
    def ours(cls, units: list[str]) -> list[str]:
        """Only units install.py placed: removing the enablement of one the
        system ships would cost logins, the network or the bus."""
        for unit in units:
            # A unit a package ships sits under /usr/lib; install.py only ever
            # places them in /etc. The prefixes cover hosts without the package.
            template = unit.split("@", 1)[0] + "@." + unit.rsplit(".", 1)[-1]
            shipped = (VENDOR_UNITS / unit).exists() or (
                "@" in unit and (VENDOR_UNITS / template).exists()
            )
            if shipped or unit.startswith(ESSENTIAL):
                raise ValueError(f"{unit}: a system-owned unit, never disabled here")
        return units


class Packages(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    removed: list[Package] = []


class Config(BaseModel):
    """The whole `migrate.toml`. Unknown keys are rejected: a misspelled
    `stale` falling back to its default would change what gets removed."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    links: list[Group] = []
    system: list[Group] = []
    units: Units = Units()
    packages: Packages = Packages()

    @model_validator(mode="after")
    def placed(self) -> Self:
        seen: set[Path] = set()
        for section, groups in (("links", self.links), ("system", self.system)):
            for entry in (e for g in groups for e in g.entries()):
                # links are removed as the user, system entries with sudo:
                # each section stays on its side of $HOME.
                if entry.path.is_relative_to(HOME) != (section == "links"):
                    side = "inside" if section == "links" else "outside"
                    raise ValueError(f"{section}: {entry.path} must be {side} {HOME}")
                if entry.path in seen:
                    raise ValueError(f"{entry.path} is listed twice")
                seen.add(entry.path)
        return self

    @classmethod
    def load(cls) -> Config:
        try:
            return cls.model_validate(tomllib.loads(CONFIG.read_text()))
        except (OSError, tomllib.TOMLDecodeError) as err:
            raise SystemExit(f"{CONFIG.name}: {err}") from None
        except ValidationError as err:
            problems = "; ".join(
                f"{'.'.join(map(str, e['loc'])) or '(root)'}: {e['msg']}"
                for e in err.errors(include_url=False)
            )
            raise SystemExit(f"{CONFIG.name}: {problems}") from None


class Context:
    """What every migration shares: the apply flag, verbosity and commands."""

    def __init__(self, apply: bool, verbose: bool, config: Config) -> None:
        self.config = config
        self.apply = apply
        self.verbose = verbose
        self.fonts_removed = False
        self.failures = 0
        # What only the operator can do, each a line of why above its command.
        self.todo: list[str] = []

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
    `note`. The base class turns those into a summary row with the items worth
    reading under it: what changes, what was kept and why, and with -v the rest.
    """

    name = ""
    title = ""
    # Changes nothing and only prints advice: shown last, after the summary of
    # the migrations that do change something, rather than as a row in it.
    advisory = False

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

    @property
    def summary(self) -> str:
        """The counts on this migration's row."""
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
        return " · ".join(parts) or f"[dim]{quiet}[/]"

    def report(self, width: int) -> int:
        """This migration's row, name padded to `width`, its items under it."""
        if self.advisory:
            console.print()
            console.rule(f"[bold yellow]{escape(self.title)}[/]")
            indent = ""
        else:
            console.print(f"[bold]{self.name:<{width}}[/]  {self.summary}")
            indent = "  "
        colour = "green" if self.ctx.apply else "yellow"
        marker = "+" if self.ctx.apply else "~"
        for item in self.changes:
            console.print(f"{indent}[{colour}]{marker}[/] {escape(item)}")
        for item in self.kept_items:
            console.print(f"{indent}[dim]= kept:[/] {escape(item)}")
        for item in self.notes:
            console.print(f"{indent}{item}")
        for item in self.settled_items if self.ctx.verbose else []:
            console.print(f"{indent}[dim]  {escape(item)}[/]")

        return len(self.changes)


class Paths(Migration):
    """Remove the paths of one `migrate.toml` section; already-gone ones are
    settled."""

    section = ""
    privileged = False

    @property
    def entries(self) -> list[Entry]:
        groups: list[Group] = getattr(self.ctx.config, self.section)
        return [entry for group in groups for entry in group.entries()]

    def migrate(self) -> None:
        for entry in self.entries:
            path = entry.path
            # Checked when the config loads too; this is the one that stands
            # between a path and `rm -rf` whatever built the entry.
            if refused := refusal(path):
                raise SystemExit(f"{self.name}: refusing to remove {path}: {refused}")
            if not path.exists() and not path.is_symlink():
                self.settled(f"gone: {path}{entry.age}")
            elif entry.safe and not self.residue(path):
                self.kept(f"{path} (a real file, not stow residue){entry.age}")
            else:
                self.change(
                    f"remove {path}{entry.age}",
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
    section = "links"


class SystemLeftovers(Paths):
    """Real files install.py had already copied, so removing the source left
    them behind."""

    name = "system-files"
    title = "Leftover system files (sudo)"
    section = "system"
    privileged = True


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

    scope = ""
    root = USER_UNITS
    privileged = False

    @property
    def units(self) -> list[str]:
        return getattr(self.ctx.config.units, self.scope)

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
    name = "retired-user-units"
    title = "Enablement of retired user units"
    scope = "user"


class RetiredSystemUnits(RetiredUnits):
    """Units install.py placed under /etc/systemd/system. Their unit files are
    removed through SystemLeftovers."""

    name = "retired-system-units"
    title = "Enablement of retired system units (sudo)"
    scope = "system"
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
    files = tuple(
        Path(f"/etc/systemd/network/20-{name}.network")
        for name in ("ethernet", "wlan", "wwan")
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

        for path in self.files:
            if path.exists() or path.is_symlink():
                self.change(
                    f"remove {path}",
                    ["rm", "-rf", "--", str(path)],
                    privileged=True,
                )
            else:
                self.settled(f"gone: {path}")


class PackageLists(Migration):
    """Print the yay commands that bring this machine in line with the lists.
    Report only: package changes are never applied here."""

    name = "packages"
    title = "Packages"
    advisory = True
    lists = REPO / "pacman/.config/pacman"
    # A list counts as this machine's once more than this share of it is
    # installed, so the GPU and gaming lists apply only where they were adopted.
    adopted_share = 0.5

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
        remove = [p for p in self.ctx.config.packages.removed if p in installed]

        if install:
            self.note(f"[yellow]missing per list:[/] {', '.join(missing_by_list)}")
            self.ctx.todo += [
                f"Install {len(install)} missing package(s):",
                f"  yay -S --needed {' '.join(install)}",
            ]
        if remove:
            self.note(f"[yellow]dropped but installed:[/] {', '.join(remove)}")
            self.ctx.todo += [
                f"Remove {len(remove)} package(s) the lists dropped:",
                f"  yay -Rns {' '.join(remove)}",
            ]
        if not install and not remove:
            self.note("[green]every adopted list is complete[/]")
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


class Migrate:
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
            table = Table(show_header=True, header_style="bold", box=None)
            table.add_column("migration", style="bold yellow")
            table.add_column("what it cleans")
            for migration in MIGRATIONS:
                table.add_row(migration.name, migration.title)
            console.print(table)
            return
        unknown = [name for name in migrations if name not in by_name]
        if unknown:
            raise click.BadParameter(
                f"{', '.join(unknown)} (known: {', '.join(by_name)})",
                param_hint="MIGRATION",
            )

        ctx = Context(yes, verbose, Config.load())
        selected = [m for m in MIGRATIONS if not migrations or m.name in migrations]
        console.rule("[bold yellow]migrate[/]" + ("" if ctx.apply else " (dry run)"))
        changes = 0
        width = max(len(migration.name) for migration in selected)
        for migration in sorted(selected, key=lambda m: m.advisory):
            step = migration(ctx)
            # Reported even when a change aborts the run, so what already
            # happened is on screen above the traceback.
            try:
                if ctx.apply:
                    step.migrate()
                else:
                    with console.status(f"Checking: {escape(step.title)}"):
                        step.migrate()
            finally:
                changes += step.report(width)

        if not ctx.apply:
            if changes:
                outcome("yellow", f"{changes} change(s) pending")
                command = shlex.join([str(REPO / "migrate.py"), "-y", *migrations])
                ctx.todo = [
                    f"Apply the {changes} change(s) marked ~ above:",
                    f"  {command}",
                    *ctx.todo,
                ]
            else:
                outcome("green", "No cleanup pending")
            if ctx.todo:
                attention(console, *ctx.todo)
            return

        # Every -y run, not only one that changed something: a run that removed
        # unit links and then died would otherwise leave the next run with
        # nothing to do and the units still loaded until reboot.
        ctx.run("systemctl", "--user", "daemon-reload")
        ctx.run("systemctl", "daemon-reload", privileged=True)
        if ctx.fonts_removed:
            ctx.run("fc-cache", "-f")
        if ctx.failures:
            outcome(
                "red", f"{ctx.failures} change(s) failed, see above; {changes} applied"
            )
        elif changes:
            outcome("green", f"{changes} change(s) applied")
            ctx.todo = [
                "Deploy the current files:",
                f"  {shlex.join(['task', '-d', str(REPO), 'deploy:linux'])}",
                *ctx.todo,
            ]
        else:
            outcome("green", "Nothing needed changing")
        if ctx.todo:
            attention(console, *ctx.todo)
        if ctx.failures:
            sys.exit(1)


if __name__ == "__main__":
    sys.exit(Migrate.cli())
