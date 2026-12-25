#!/usr/bin/env -S sh -c 'd="$(dirname "$0")"; uv sync -q --locked --project "$d" && exec "$d/.venv/bin/python" "$0" "$@"'
# vim: ft=python
"""Install a package's tracked files as real files, where stow would link them.

Stow owns every package under `~`, and its symlinks are the point there: an
edit in the repo is live with no redeploy, and a stale deployed copy is
impossible. Some packages cannot have that property. `rootfs` targets `/`,
where a bare `git checkout` would rewrite live system config and where several
readers cannot follow a link into /home at all -- the kernel reads modprobe.d
at module load, and the geoclue units run before /home is mounted. `obs`
targets `~` but saves its config by writing a temp file and renaming it over
the target, which replaces a symlink with a real file on the first save.

A package opts in by carrying a `.install.toml` at its root. That file, not
this script, says where the package lands, who owns it, whether writing needs
sudo, which paths need special handling, and what to run afterwards. Nothing
about a specific package is hardcoded here -- only the strategies those rules
name are.

    ./install.py                every package that has a .install.toml
    ./install.py obs rootfs     only these
    ./install.py -n             diff everything, change nothing
    ./install.py --dirty        untracked files too, not just the index
    ./install.py -v             include hidden diffs, unchanged files and every command

Two path groups get extra care, both declared by `rootfs/.install.toml` rather
than assumed here. `etc/sudoers.d` is validated with `visudo` before anything
is written and again after (`validate: sudoers`), and `etc/pam.d` is placed by
an atomic rename rather than `install` (`write: atomic`), because a
half-written PAM service file denies every login.

Runs on the root project the trampoline syncs. Provisioning installs `uv`
(through mise) before it deploys the dotfiles, so it is there by now.
"""

from __future__ import annotations

import difflib
import json
import logging
import os
import shlex
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from grp import getgrgid
from pathlib import Path
from pwd import getpwuid
from typing import Annotated, Literal, Protocol, Self, TextIO

import click
from dotlib.cli import attention, create_logger
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictStr,
    StringConstraints,
    ValidationError,
    model_validator,
)
from rich.console import Console
from rich.markup import escape
from rich.table import Table
from rich.text import Text

REPO = Path(__file__).resolve().parent
BACKUPS = Path(os.path.expanduser("~/.local/state/dotfiles/install"))
CONFIG = ".install.toml"
MANIFEST = "manifest.json"
SPAWN_TIMEOUT = 300


class Write(StrEnum):
    """What a rule's `write` may name; see the writer of the same name."""

    INSTALL = "install"
    ATOMIC = "atomic"


class Validate(StrEnum):
    """What a rule's `validate` may name; see the validator of the same name."""

    SUDOERS = "sudoers"


class Output(StrEnum):
    """What a command's `stdout` or `stderr` does. A hidden stream is still
    printed with -v, and in full when the command fails."""

    SHOW = "show"
    HIDE = "hide"


@dataclass(frozen=True)
class Command:
    """One `[[post]]` command and which of its streams are shown. `sudo` None
    follows the package."""

    argv: tuple[str, ...]
    stdout: Output = Output.SHOW
    stderr: Output = Output.SHOW
    sudo: bool | None = None

    def merge(self, other: Command) -> Command:
        """The same argv asked for twice: a stream either asker shows is shown."""

        def louder(a: Output, b: Output) -> Output:
            return Output.SHOW if Output.SHOW in (a, b) else Output.HIDE

        return Command(
            self.argv,
            louder(self.stdout, other.stdout),
            louder(self.stderr, other.stderr),
            self.sudo,
        )


# Safety floors keyed on the DESTINATION path rather than on a package. "A file
# landing in /etc/sudoers.d must be syntax-checked" is a property of sudo, and
# "a file landing in /etc/pam.d must be placed atomically" a property of PAM;
# neither is a property of whichever package happens to carry the file. Before
# this script read config, both were hardcoded and so could not be forgotten.
# Config may make a rule stricter; it can never drop a floor.
FLOORS = (
    ("/etc/sudoers.d/", None, Validate.SUDOERS),
    ("/etc/pam.d/", Write.ATOMIC, None),
)

log = logging.getLogger("install")
# soft_wrap: a diff or path longer than the terminal stays one line rather than
# being broken mid-token, which matters most when the output is captured.
# stderr: a closed stdout (piped into `head`) must not abort a run between two
# writes, before the sudoers gate and the post commands.
console = Console(stderr=True, highlight=False, soft_wrap=True)


def section(title: str) -> None:
    console.print()
    console.rule(f"[bold yellow]{escape(title)}[/]")


def outcome(colour: str, text: str) -> None:
    """The closing rule: green done, yellow pending, red failed."""
    console.print()
    console.rule(f"[bold {colour}]{escape(text)}[/]")


def me() -> str:
    """`user:group` of whoever is running this, the default owner."""
    return f"{getpwuid(os.getuid()).pw_name}:{getgrgid(os.getgid()).gr_name}"


@dataclass(frozen=True)
class Rule:
    """A set of path prefixes inside a package and how their files are handled."""

    paths: tuple[str, ...]
    write: Write
    validate: Validate | None


@dataclass(frozen=True)
class Package:
    """One `.install.toml` -- everything this script knows about a package."""

    name: str
    target: Path
    owner: str
    sudo: bool
    diff: bool
    dir_mode: str
    modes: dict[str, str]
    ignore: tuple[str, ...]
    rules: tuple[Rule, ...]
    post: tuple[Command, ...]

    def rule(self, relative: str) -> Rule | None:
        """The first rule matching a package-relative path, if any."""
        for rule in self.rules:
            if relative.startswith(rule.paths):
                return rule
        return None

    def privileged(self, cmd: list[str]) -> list[str]:
        return ["sudo", *cmd] if self.sudo else cmd


@dataclass(frozen=True)
class Entry:
    """One tracked file and where it lands on the system."""

    package: Package
    relative: str
    mode: str

    @property
    def source(self) -> str:
        """Path as git spells it, package segment included."""
        return f"{self.package.name}/{self.relative}"

    @property
    def dest(self) -> Path:
        return self.package.target / self.relative

    @property
    def rule(self) -> Rule | None:
        """How this file is written and validated: config, plus any floor.

        None means the ordinary path -- `install`, no validation.
        """
        configured = self.package.rule(self.relative)
        write = configured.write if configured else Write.INSTALL
        validate = configured.validate if configured else None

        dest = str(self.dest)
        for prefix, floor_write, floor_validate in FLOORS:
            if dest.startswith(prefix):
                write = floor_write or write
                validate = floor_validate or validate

        if write is Write.INSTALL and validate is None:
            return None
        return Rule((), write, validate)


@dataclass
class Change:
    """Everything that differs between a tracked file and its system path."""

    entry: Entry
    kind: str
    link: str | None
    mode: str | None
    owner: str | None
    content: str

    @property
    def needed(self) -> bool:
        return bool(self.decisions)

    @property
    def decisions(self) -> list[str]:
        """What will actually be done to this path, in plain words."""
        entry = self.entry
        owner = entry.package.owner
        if self.kind == "symlink":
            target = f"mode {entry.mode}, owner {owner}"
            return [f"replace the symlink with a regular file, {target}"]
        if self.kind == "missing":
            return [f"create the file, mode {entry.mode}, owner {owner}"]

        todo = []
        if self.content:
            todo.append("overwrite the content from the repo")
        if self.mode != entry.mode:
            todo.append(f"chmod {self.mode} -> {entry.mode}")
        if self.owner != owner:
            todo.append(f"chown {self.owner} -> {owner}")
        return todo

    def restore(self, backup: Path) -> str:
        """The command, run as root, that puts back what was here before."""
        dest = str(self.entry.dest)
        if self.kind == "missing":
            return shlex.join(["rm", "-f", dest])
        if self.kind == "symlink":
            return shlex.join(["ln", "-sfn", str(self.link), dest])
        user, group = str(self.owner).split(":")
        saved = str(backup / self.entry.source)
        return shlex.join(
            ["install", "-m", str(self.mode), "-o", user, "-g", group, saved, dest]
        )


def git(*args: str) -> str:
    cmd = ["git", "-C", str(REPO), *args]
    log.debug("spawn: %s", " ".join(cmd))
    done = subprocess.run(
        cmd, check=True, capture_output=True, text=True, timeout=SPAWN_TIMEOUT
    )
    if done.stderr.strip():
        log.warning("git: %s", done.stderr.strip())
    return done.stdout


# Strict: no coercion. "true" is not a bool and 1 is not a string, and a bare
# string where a list belongs is an error -- `tuple("etc/pam.d/")` would be ten
# one-character prefixes, matching nearly every path instead of the directory.
NonEmpty = Annotated[StrictStr, StringConstraints(min_length=1)]
# What `stat` prints, so a declared mode compares equal to the live one: "440"
# would install fine and then read as changed on every run.
Mode = Annotated[StrictStr, StringConstraints(pattern=r"^[0-7]{4}$")]
Owner = Annotated[StrictStr, StringConstraints(pattern=r"^[^:\s]+:[^:\s]+$")]


class RuleConfig(BaseModel):
    """One `[[rules]]` table. Unknown keys are rejected rather than ignored:
    this decides whether a sudoers snippet gets validated, and a dropped typo
    is exactly the failure that would not be noticed."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    paths: Annotated[list[NonEmpty], Field(min_length=1)]
    write: Write = Write.INSTALL
    check: Validate | None = Field(None, alias="validate")


class PostConfig(BaseModel):
    """One `[[post]]` table. `run` is an argv list, or a string run through
    `shell -c`; `sudo` overrides the package's for this command alone."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    run: Annotated[list[NonEmpty], Field(min_length=1)] | NonEmpty
    shell: Literal["sh", "bash"] | None = None
    sudo: StrictBool | None = None
    stdout: Output = Output.SHOW
    stderr: Output = Output.SHOW

    @model_validator(mode="after")
    def shaped(self) -> Self:
        if self.shell and not isinstance(self.run, str):
            raise ValueError("shell applies only when run is a string")
        return self

    def command(self) -> Command:
        argv = (
            (self.shell or "sh", "-c", self.run)
            if isinstance(self.run, str)
            else tuple(self.run)
        )
        return Command(argv, self.stdout, self.stderr, self.sudo)


class PackageConfig(BaseModel):
    """A whole `.install.toml`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    target: NonEmpty = "~"
    sudo: StrictBool = False
    diff: StrictBool = True
    owner: Owner | None = None
    dir_mode: Mode = "0755"
    modes: dict[NonEmpty, Mode] = {}
    ignore: list[NonEmpty] = []
    rules: list[RuleConfig] = []
    post: list[PostConfig] = []

    def package(self, name: str) -> Package:
        return Package(
            name=name,
            target=Path(os.path.expanduser(self.target)),
            # A package that writes as root owns its files as root. Defaulting
            # to the invoking user would drop cenk-owned files into /etc, and
            # sudo refuses to read a sudoers snippet it does not own.
            owner=self.owner or ("root:root" if self.sudo else me()),
            sudo=self.sudo,
            diff=self.diff,
            dir_mode=self.dir_mode,
            modes=dict(self.modes),
            ignore=tuple(self.ignore),
            rules=tuple(
                Rule(tuple(rule.paths), rule.write, rule.check) for rule in self.rules
            ),
            post=tuple(c.command() for c in self.post),
        )


def load(name: str) -> Package:
    """Read one package's `.install.toml`, or fail with what is wrong with it."""
    path = REPO / name / CONFIG
    try:
        raw = tomllib.loads(path.read_text())
        return PackageConfig.model_validate(raw).package(name)
    except FileNotFoundError:
        raise SystemExit(
            f"{name}: no {CONFIG}, so this script does not install it"
        ) from None
    except tomllib.TOMLDecodeError as err:
        raise SystemExit(f"{name}/{CONFIG}: {err}") from None
    except ValidationError as err:
        problems = "; ".join(
            f"{'.'.join(map(str, e['loc'])) or '(root)'}: {e['msg']} "
            f"(got {e['input']!r})"
            for e in err.errors(include_url=False)
        )
        raise SystemExit(f"{name}/{CONFIG}: {problems}") from None


def installable() -> list[str]:
    """Every package carrying a `.install.toml`, in repo order."""
    return sorted(
        path.parent.name for path in REPO.glob(f"*/{CONFIG}") if path.parent.is_dir()
    )


def manifest(package: Package, *, dirty: bool) -> list[Entry]:
    """Every file this script installs for a package, derived from git.

    Three separate hand counts of `rootfs` disagreed; the index is the only
    source that cannot drift as files are added. That does mean a file written
    but never `git add`ed is not installed and is not reported missing either,
    which `dirty` exists to cover.
    """
    listed = [
        (source, git_mode)
        for git_mode, _, _, source in (
            line.split(maxsplit=3)
            for line in git("ls-files", "-s", package.name).splitlines()
        )
    ]
    if dirty:
        # An untracked file has no index entry, so its mode comes off disk in
        # the two values git would have recorded. `--exclude-standard` keeps
        # .gitignore honoured, which is what holds the gitignored credential
        # files out of a dirty run.
        for source in git(
            "ls-files", "-o", "--exclude-standard", package.name
        ).splitlines():
            path = REPO / source
            if path.is_symlink():
                git_mode = "120000"
            elif os.access(path, os.X_OK):
                git_mode = "100755"
            else:
                git_mode = "100644"
            listed.append((source, git_mode))

    entries = []
    known: set[str] = set()
    for source, git_mode in listed:
        relative = source.split("/", 1)[1]
        if relative == CONFIG:
            continue
        known.add(relative)
        if relative.startswith(package.ignore):
            continue
        if git_mode not in ("100644", "100755"):
            # 120000 is a tracked symlink, 160000 a submodule. `install` would
            # dereference the first and choke on the second; neither belongs in
            # a destination path, so fail loudly rather than install something
            # odd.
            raise ValueError(f"{source}: unsupported git mode {git_mode}")
        # Git records only the executable bit, so it yields 0644 or 0755 and
        # nothing else. Any path whose mode is load-bearing beyond that needs a
        # `modes` entry in the package config.
        mode = package.modes.get(relative, "0755" if git_mode == "100755" else "0644")
        entries.append(Entry(package, relative, mode))

    # A configured path that matches no tracked file does nothing, and says
    # nothing. The likely mistake is the old package-prefixed spelling
    # ("rootfs/etc/sudoers.d/clamav"), which would quietly install that file
    # 0644 instead of 0440 and skip the rule that validates it.
    inert = [f"modes[{key!r}]" for key in package.modes if key not in known]
    inert += [
        f"ignore[{prefix!r}]"
        for prefix in package.ignore
        if not any(name.startswith(prefix) for name in known)
    ]
    inert += [
        f"rules[].paths[{prefix!r}]"
        for rule in package.rules
        for prefix in rule.paths
        if not any(name.startswith(prefix) for name in known)
    ]
    if inert:
        raise SystemExit(
            f"{package.name}/{CONFIG}: matches no file: {', '.join(inert)}"
        )
    return sorted(entries, key=lambda e: e.relative)


def read(path: Path) -> bytes:
    """Current content of a destination path, empty when it does not exist.

    Bytes, not text: a package may carry images (opendeck's button icons) or
    anything else that is not UTF-8, and a comparison that decodes first would
    raise on the first PNG rather than report a difference.
    """
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return b""
    except PermissionError:
        done = subprocess.run(
            ["sudo", "-n", "cat", str(path)],
            check=False,
            capture_output=True,
            timeout=SPAWN_TIMEOUT,
        )
        return done.stdout if done.returncode == 0 else b""


def record(change: Change, saved: str | None) -> dict[str, object]:
    """One backup manifest entry: what was there, and what replaced it.

    `previous` is what a restore has to put back; `saved` is null when there was
    nothing to save because the path did not exist.
    """
    entry = change.entry
    previous: dict[str, object] = {"kind": change.kind}
    if change.kind == "symlink":
        previous["link"] = change.link
    elif change.kind == "file":
        previous["mode"] = change.mode
        previous["owner"] = change.owner
    return {
        "dest": str(entry.dest),
        "source": entry.source,
        "package": entry.package.name,
        "saved": saved,
        "previous": previous,
        "installed": {"mode": entry.mode, "owner": entry.package.owner},
        "decisions": change.decisions,
    }


def read_strict(path: Path) -> bytes:
    """Content of a destination path, raising rather than yielding "" on failure.

    `read()` folds missing, empty and unreadable into the same empty result.
    That is harmless for a diff and destructive for a backup: an unreadable
    file would be saved as zero bytes and then overwritten, losing the only
    copy behind a backup that looks like it worked.
    """
    try:
        return path.read_bytes()
    except PermissionError:
        done = subprocess.run(
            ["sudo", "-n", "cat", str(path)],
            check=False,
            capture_output=True,
            timeout=SPAWN_TIMEOUT,
        )
        if done.returncode != 0:
            raise PermissionError(f"cannot read {path} to back it up") from None
        return done.stdout


def attributes(path: Path) -> tuple[str, str] | None:
    """Mode and `owner:group` of a path, without following symlinks."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    except PermissionError:
        done = subprocess.run(
            ["sudo", "-n", "stat", "-c", "%a %U:%G", str(path)],
            check=False,
            capture_output=True,
            text=True,
            timeout=SPAWN_TIMEOUT,
        )
        if done.returncode != 0:
            return None
        mode, owner = done.stdout.split()
        return mode.zfill(4), owner

    return (
        format(info.st_mode & 0o7777, "04o"),
        f"{getpwuid(info.st_uid).pw_name}:{getgrgid(info.st_gid).gr_name}",
    )


def difference(entry: Entry, live: bytes, wanted: bytes) -> str:
    """A readable account of how two byte strings differ. Empty means equal.

    A unified diff where both sides are text, and a one-line summary where
    either side is not -- an image that changed still has to be reported, and
    dumping it to a terminal is worse than saying so.
    """
    if live == wanted:
        return ""
    if not entry.package.diff and not log.isEnabledFor(logging.DEBUG):
        return "content differs (use -v to show diff)\n"
    try:
        before = live.decode().splitlines(keepends=True)
        after = wanted.decode().splitlines(keepends=True)
    except UnicodeDecodeError:
        return (
            f"binary content differs: {len(live)} bytes live, "
            f"{len(wanted)} bytes in {entry.source}\n"
        )
    return "".join(
        difflib.unified_diff(
            before,
            after,
            fromfile=f"{entry.dest} (live)",
            tofile=f"{entry.source} (repo)",
        )
    )


def inspect(entry: Entry) -> Change:
    """Compare one tracked file against its destination on every axis.

    Content equality alone is the wrong test: a path being taken over from stow
    is a symlink INTO the repo, so it reads back byte-identical while still
    needing to become a real file. The symlink case is checked first because
    lstat on a symlink reports mode 0777, which means nothing.
    """
    if entry.dest.is_symlink():
        return Change(entry, "symlink", os.readlink(entry.dest), None, None, "")

    found = attributes(entry.dest)
    if found is None:
        return Change(entry, "missing", None, None, None, "")

    wanted = (REPO / entry.source).read_bytes()
    live = read(entry.dest)
    mode, owner = found
    return Change(entry, "file", None, mode, owner, difference(entry, live, wanted))


def report(change: Change) -> None:
    """One changing file: where it lands, what happens to it, and the diff."""
    entry = change.entry
    console.print(f"  [yellow]~[/] {escape(str(entry.dest))}")
    console.print(f"      [dim]from {escape(entry.source)}[/]")
    rule = entry.rule
    if rule is not None:
        detail = f"written {rule.write}"
        if rule.validate:
            detail += f", validated as {rule.validate}"
        console.print(f"      [dim]{detail}[/]")
    if change.kind == "symlink":
        console.print(f"      [dim]was a symlink to {escape(str(change.link))}[/]")
    for decision in change.decisions:
        console.print(f"      {escape(decision)}")
    for line in change.content.splitlines():
        if line.startswith(("+++", "---", "@@")):
            style = "dim"
        elif line.startswith("+"):
            style = "green"
        elif line.startswith("-"):
            style = "red"
        else:
            style = "default"
        console.print(Text("        " + line, style=style))


@dataclass
class Directory:
    """A destination directory and what installing into it would do to it."""

    package: Package
    path: Path
    mode: str | None
    owner: str | None

    @property
    def exists(self) -> bool:
        return self.mode is not None

    @property
    def changes(self) -> bool:
        """`install -d -m` chmods a directory that already exists."""
        return bool(self.decisions)

    @property
    def decisions(self) -> list[str]:
        wanted = self.package.dir_mode
        if not self.exists:
            return [f"create the directory, mode {wanted}, owner {self.package.owner}"]
        if self.mode != wanted:
            return [f"chmod {self.mode} -> {wanted}"]
        return []


def directories(changes: list[Change]) -> list[Directory]:
    """Every destination directory involved, including ancestors to create.

    Reported whether or not it needs work: `install -d -m` runs against each one
    and will chmod an existing directory, so a mode that is about to change
    silently is exactly what this is here to surface.
    """
    seen: dict[Path, Directory] = {}
    for change in changes:
        path = change.entry.dest.parent
        while path not in seen:
            found = attributes(path)
            seen[path] = Directory(change.entry.package, path, *(found or (None, None)))
            if found is not None or path == path.parent:
                break
            path = path.parent
    return sorted(seen.values(), key=lambda d: d.path)


def report_directories(dirs: list[Directory]) -> None:
    """Only directories that change are worth reading; the rest go to -v."""
    altered = [d for d in dirs if d.changes]
    if altered:
        section(f"Directories ({len(altered)} of {len(dirs)} change)")
    for entry in dirs:
        if entry.changes:
            console.print(f"  [yellow]~[/] {escape(str(entry.path))}")
            for decision in entry.decisions:
                console.print(f"      {escape(decision)}")
        else:
            log.debug(
                "  %s (mode %s, owner %s left alone)",
                entry.path,
                entry.mode,
                entry.owner,
            )


class Writer(Protocol):
    """How a file is put at its destination: the adapter `Write` names."""

    def write(self, entry: Entry, place: list[str]) -> None:
        """Run `place` (an `install` argv minus its destination) for `entry`."""
        ...


class InstallWriter:
    """`Write.INSTALL`, the default: `install(1)`, which is unlink-then-create
    (verified by strace), so a crash between the two leaves the path missing.
    For most files that is a transient nuisance."""

    def write(self, entry: Entry, place: list[str]) -> None:
        run([*place, str(entry.dest)])


class AtomicWriter:
    """`Write.ATOMIC`. For a PAM service file a missing path is not a nuisance:
    /etc/pam.d/other is pam_deny + pam_warn on all four stanzas, so it denies
    every authentication attempt until someone repairs it by hand. This stages
    a temp file in the same directory and rename(2)s it over the target, which
    has no state where the path does not resolve."""

    def write(self, entry: Entry, place: list[str]) -> None:
        # Same directory, so the rename stays on one filesystem.
        staged = entry.dest.with_name(f"{entry.dest.name}.installing")
        run([*place, str(staged)])
        run(entry.package.privileged(["mv", "-T", str(staged), str(entry.dest)]))


class Validator(Protocol):
    """The adapter `Validate` names: a check on each candidate before anything
    is written, and a gate over the result after."""

    def check(self, entry: Entry) -> str | None:
        """Problem with one candidate before it is written. None means fine."""
        ...

    def gate(self, packages: list[Package]) -> bool:
        """Whether the installed result is valid, for every contributor."""
        ...


class SudoersValidator:
    """`Validate.SUDOERS`. sudo refuses to read a snippet it considers
    malformed, so a candidate is checked BEFORE it is written. `visudo -c -f`
    checks syntax only -- the owner and mode checks run only when no path
    argument is given -- so a run that touches these also re-runs a pathless
    `visudo -c` afterwards as its gate."""

    def check(self, entry: Entry) -> str | None:
        cmd = ["visudo", "-c", "-f", str(REPO / entry.source)]
        log.debug("spawn: %s", " ".join(cmd))
        done = subprocess.run(
            cmd, check=False, capture_output=True, text=True, timeout=SPAWN_TIMEOUT
        )
        if done.returncode == 0:
            console.print(f"sudoers syntax: [green]ok[/] {escape(entry.source)}")
            return None
        # visudo reports the offending line on stderr, the summary on stdout
        detail = (done.stderr.strip() or done.stdout.strip()).replace("\n", "; ")
        return f"{entry.source}: {detail}"

    def gate(self, packages: list[Package]) -> bool:
        # Every contributor rather than one: a pathless `visudo -c` reads the
        # system sudoers, so it needs root whenever any contributor writes as
        # root. Picking a single package would let a `sudo: false` one run the
        # check unprivileged and report a false failure on a good sudoers tree.
        cmd = ["visudo", "-c"]
        if any(package.sudo for package in packages):
            cmd = ["sudo", *cmd]
        log.debug("spawn: %s", " ".join(cmd))
        done = subprocess.run(
            cmd, check=False, capture_output=True, text=True, timeout=SPAWN_TIMEOUT
        )
        for line in done.stdout.splitlines():
            console.print(f"  {escape(line)}")
        return done.returncode == 0


def validator(kind: Validate) -> Validator:
    """The validator a rule names; shared by the check and the gate."""
    match kind:
        case Validate.SUDOERS:
            return SudoersValidator()
        case _:
            raise NotImplementedError(f"no validator for {kind}")


def preflight(pending: list[Change]) -> list[str]:
    """Validate every candidate before anything is written. Empty means go.

    Runs as one pass over the whole set, across every package, so a file that
    would be rejected stops the run with the system untouched rather than after
    N paths have already been replaced.
    """
    problems = []
    for change in pending:
        entry = change.entry
        rule = entry.rule
        if rule is None or rule.validate is None:
            continue
        if problem := validator(rule.validate).check(entry):
            problems.append(problem)
    return problems


def post_commands(packages: list[Package]) -> dict[Command, list[str]]:
    """Post-install commands to run, deduped, in declaration order.

    Two packages that both drop systemd units both ask for a daemon-reload.
    Running it once is the same outcome and a far shorter log, so identical
    resolved argv collapse, remembering every package that asked for it.
    """
    commands: dict[tuple[str, ...], Command] = {}
    askers: dict[tuple[str, ...], list[str]] = {}
    for package in packages:
        for cmd in package.post:
            sudo = package.sudo if cmd.sudo is None else cmd.sudo
            argv = ("sudo", *cmd.argv) if sudo else cmd.argv
            resolved = Command(argv, cmd.stdout, cmd.stderr, sudo)
            commands[argv] = (
                commands[argv].merge(resolved) if argv in commands else resolved
            )
            askers.setdefault(argv, []).append(package.name)
    return {commands[argv]: names for argv, names in askers.items()}


def run_post(packages: list[Package], *, dry_run: bool) -> None:
    """Run every selected package's post commands, whatever this run installed.

    Deliberately not conditional on having installed something. These are
    reloads -- `daemon-reload`, `udevadm control --reload`, `sysctl --system`
    -- and they are what makes an installed unit or rule take effect. A run
    that installs files and then dies before reloading would otherwise leave
    the next run reporting "0 need work" and never reloading at all, so a
    fresh unit stays unknown to systemd until reboot with nothing saying so.
    They are idempotent and cheap; skipping them is the only expensive option.
    """
    wanted = post_commands(packages)
    if not wanted:
        return
    section("Afterwards" + (" (would run)" if dry_run else ""))
    for cmd, asked in wanted.items():
        hidden = [
            name
            for name, output in (("stdout", cmd.stdout), ("stderr", cmd.stderr))
            if output is Output.HIDE
        ]
        # Struck through on a terminal; spelled out where styling is dropped,
        # since a plain "stdout" would read as the opposite.
        quiet = "".join(
            f" [dim strike]{name}[/]" if console.is_terminal else f" ({name} hidden)"
            for name in hidden
        )
        console.print(
            f"[yellow]$[/] {escape(' '.join(cmd.argv))}"
            f"  [dim]({', '.join(asked)})[/]{quiet}"
        )
        if not dry_run:
            run(list(cmd.argv), stdout=cmd.stdout, stderr=cmd.stderr)


def install_file(entry: Entry) -> Write:
    """Put one repo file at its destination with its declared mode and owner."""
    package = entry.package
    user, group = package.owner.split(":")
    run(
        package.privileged(
            ["install", "-d", "-m", package.dir_mode, str(entry.dest.parent)]
        )
    )
    place = package.privileged(
        [
            "install",
            "-m",
            entry.mode,
            "-o",
            user,
            "-g",
            group,
            str(REPO / entry.source),
        ]
    )

    rule = entry.rule
    write = rule.write if rule else Write.INSTALL
    writer: Writer
    match write:
        case Write.INSTALL:
            writer = InstallWriter()
        case Write.ATOMIC:
            writer = AtomicWriter()
        case _:
            raise NotImplementedError(f"no writer for {write}")
    writer.write(entry, place)
    return write


def run(
    cmd: list[str],
    *,
    dry_run: bool = False,
    stdout: Output = Output.SHOW,
    stderr: Output = Output.SHOW,
) -> None:
    """Run one command. A shown stream goes straight to stderr; a hidden one is
    captured and printed only with -v or when the command fails. Capturing does
    not hide sudo's password prompt, which reads /dev/tty."""
    log.debug("spawn: %s", " ".join(cmd))
    if dry_run:
        return

    def sink(output: Output) -> int | TextIO:
        return subprocess.PIPE if output is Output.HIDE else sys.stderr

    done = subprocess.run(
        cmd,
        check=False,
        stdout=sink(stdout),
        stderr=sink(stderr),
        text=True,
        timeout=SPAWN_TIMEOUT,
    )
    hidden = [
        line
        for captured in (done.stdout, done.stderr)
        if captured
        for line in captured.strip().splitlines()
    ]
    if done.returncode != 0:
        log.error("failed (exit %d): %s", done.returncode, " ".join(cmd))
        for line in hidden:
            log.error("  %s", line)
        done.check_returncode()
    for line in hidden:
        log.debug("  %s", line)


def install(packages_named: tuple[str, ...], *, dry_run: bool, dirty: bool) -> int:
    available = installable()
    names = list(packages_named) or available
    unknown = [name for name in names if name not in available]
    if unknown:
        log.error("no %s in: %s", CONFIG, ", ".join(unknown))
        log.error("packages this script installs: %s", ", ".join(available))
        return 1

    packages = [load(name) for name in names]
    section("install" + (" (dry run)" if dry_run else ""))
    table = Table(show_header=True, header_style="bold", box=None)
    table.add_column("package", style="bold")
    table.add_column("target", style="yellow")
    table.add_column("owner")
    table.add_column("sudo", justify="center")
    for package in packages:
        table.add_row(
            package.name,
            escape(str(package.target)),
            package.owner,
            "[red]yes[/]" if package.sudo else "[dim]no[/]",
        )
    console.print(table)
    if dirty:
        console.print("[yellow]untracked files included[/], gitignored paths still not")

    with console.status("Comparing files with the repo..."):
        changes = [inspect(e) for p in packages for e in manifest(p, dirty=dirty)]
    pending = [c for c in changes if c.needed]
    settled = [c for c in changes if not c.needed]

    section("Files")
    counts = f"[bold]{len(changes)}[/] files · [green]{len(settled)} up to date[/]"
    if pending:
        counts += f" · [yellow]{len(pending)} to change[/]"
    console.print(counts)
    for change in settled:
        log.debug(
            "  %s (mode %s, owner %s)", change.entry.dest, change.mode, change.owner
        )
    for change in pending:
        report(change)

    if not pending:
        run_post(packages, dry_run=dry_run)
        outcome("green", "Everything is up to date")
        return 0

    report_directories(directories(pending))

    section("Checks")
    problems = preflight(pending)
    for problem in problems:
        log.error("%s", problem)
    if problems:
        log.error("refusing to install anything; nothing was changed")
        outcome("red", "Nothing installed: a check failed")
        return 1
    console.print("checks: [green]every candidate passed[/]")

    if dry_run:
        run_post(packages, dry_run=True)
        outcome("yellow", f"Dry run: {len(pending)} file(s) would change")
        flags = ["--dirty"] if dirty else []
        attention(
            console,
            f"Install the {len(pending)} file(s) marked ~ above:",
            f"  {shlex.join([str(REPO / 'install.py'), *flags, *packages_named])}",
        )
        return 0

    stamp = datetime.now(UTC)
    backup = BACKUPS / stamp.strftime("%Y%m%d-%H%M%S")
    # Named before the first write, so a mid-run failure still says where.
    section("Backup")
    console.print(f"backup:   [yellow]{escape(str(backup))}[/]")

    # Back everything up BEFORE installing anything, so a file that cannot be
    # read aborts the run with the system untouched. Interleaving the two would
    # leave the first N paths already replaced when the N+1th fails -- stow
    # plans every package and then aborts wholesale, and this keeps that.
    saved_entries = []
    for change in pending:
        entry = change.entry
        if change.kind == "missing":
            saved_entries.append(record(change, None))
            continue
        # Keyed by source, package segment included: two packages can otherwise
        # hold the same relative path and clobber each other's backup.
        saved = backup / entry.source
        saved.parent.mkdir(parents=True, exist_ok=True)
        saved.write_bytes(read_strict(entry.dest))
        saved_entries.append(record(change, entry.source))
        log.debug("  backed up %s to %s", entry.dest, saved)

    notes = backup / MANIFEST
    notes.parent.mkdir(parents=True, exist_ok=True)
    notes.write_text(
        json.dumps(
            {
                "created": stamp.isoformat(timespec="seconds"),
                "repo": str(REPO),
                "backup": str(backup),
                "packages": [p.name for p in packages],
                "entries": saved_entries,
            },
            indent=2,
        )
        + "\n"
    )
    console.print(f"saved:    [bold]{len(saved_entries)}[/] file(s)")
    console.print(f"manifest: [dim]{notes.name}[/]")

    section("Installing")
    gated: dict[Validate, list[Package]] = {}
    for change in pending:
        entry = change.entry
        write = install_file(entry)
        rule = entry.rule
        if rule is not None and rule.validate is not None:
            gated.setdefault(rule.validate, [])
            if entry.package not in gated[rule.validate]:
                gated[rule.validate].append(entry.package)
        suffix = "" if write is Write.INSTALL else f" [dim]({write})[/]"
        console.print(f"[green]+[/] {escape(str(entry.dest))}{suffix}")

    for strategy, contributors in gated.items():
        section(f"Verifying {strategy} as installed")
        console.print(f"[dim]{', '.join(p.name for p in contributors)}[/]")
        if not validator(strategy).gate(contributors):
            log.error("%s is NOT valid; the backup is in %s", strategy, backup)
            outcome("red", f"{strategy} is NOT valid")
            attention(
                console,
                "Restore the previous files now, in a root shell without sudo:",
                "  pkexec bash",
                *(
                    f"  {change.restore(backup)}"
                    for change in pending
                    if change.entry.rule and change.entry.rule.validate is strategy
                ),
            )
            return 1

    run_post(packages, dry_run=False)

    outcome("green", f"Installed {len(pending)} file(s)")
    console.print(f"backup:  [yellow]{escape(str(backup))}[/]")
    console.print("restore: [dim]take <saved> and previous.* from the manifest[/]")
    console.print(f"    cp {backup}/<saved> <dest>", markup=False, style="dim")
    console.print(
        "    chmod <previous.mode> <dest> && chown <previous.owner> <dest>",
        markup=False,
        style="dim",
    )
    console.print("    [dim](both with sudo for a package that declares it)[/]")
    return 0


class Install:
    """Owns the CLI: pick the packages, then plan, check and install them."""

    @click.command(context_settings={"help_option_names": ["-h", "--help"]})
    @click.argument("packages", nargs=-1, metavar="[PACKAGE]...")
    @click.option(
        "-n", "--dry-run", is_flag=True, help="Show the diffs and change nothing."
    )
    @click.option(
        "--dirty",
        is_flag=True,
        help="Install untracked files too. Gitignored paths stay out.",
    )
    @click.option(
        "-v", "--verbose", is_flag=True, help="Show hidden diffs and unchanged files."
    )
    def cli(packages: tuple[str, ...], dry_run: bool, dirty: bool, verbose: bool):
        """Install packages' tracked files as real files, where stow would link."""
        create_logger(verbose)
        sys.exit(install(packages, dry_run=dry_run, dirty=dirty))


if __name__ == "__main__":
    Install.cli()
