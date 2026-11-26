"""Telling the user something happened, by popup, by sound, or by bell.

All three answer the same question - how does a script get the user's
attention - and all go quiet when nothing is there to notice. Manipulating
audio that belongs to other applications is a different job and lives in
`audio`."""

from __future__ import annotations

import configparser
import logging
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import ClassVar

from .desktop import is_headless
from .overlay import Overlay, OverlayPosition, OverlaySlot

log = logging.getLogger(__name__)


class NotifyChannel(StrEnum):
    """Where a message goes.

    The card is the default because it replaces itself in place, so a job that
    reports several times leaves one row rather than a stack of popups. The
    desktop notification is for something worth surviving the glance away."""

    OSD = "osd"
    DESKTOP = "desktop"


class Urgency(StrEnum):
    """notify-send urgency. Critical holds the popup until dismissed, which is
    the difference between a heads-up and something that must not be missed."""

    LOW = "low"
    NORMAL = "normal"
    CRITICAL = "critical"


class OsdIcon(StrEnum):
    """Freedesktop icon names, so the card says what kind of work this is."""

    MIC = "audio-input-microphone"
    # Not `audio-speakers`: Tela ships that one with a NaN arc, and GTK 4.22
    # spins on it, leaking gigabytes a second until the process drawing it is
    # OOM-killed.
    SPEAKER = "audio-volume-high"
    THINKING = "system-run"
    WRITING = "document-edit-symbolic"
    DONE = "object-select"
    ERROR = "dialog-error"


@dataclass(frozen=True)
class Status:
    """What a piece of work is doing now, named in the card's pill.

    Callers own their phases; this only carries one. A symbolic icon is
    tinted to the pill's text colour. `color` and `foreground` are CSS colours
    for the pill's fill and text; left empty, the theme's accent pair."""

    label: str
    icon: str = ""
    color: str = ""
    foreground: str = ""


class Notification:
    """Telling the user how a piece of work is going.

    Title and icons belong to the script rather than the message, so they are
    bound once and every call after that carries only what changed. The same
    message text serves either channel; only the icon differs, because
    the two resolve a freedesktop name against different icon sets.

    Both channels go quiet when headless — there is nobody to tell."""

    # The card hides itself when this runs out, so a caller that stops
    # refreshing never leaves a stale card behind. Long enough to span the gap
    # between one phase of a job and the next, so the card stays up rather
    # than blinking out between them; `dismiss` and `hide` take it down at once.
    HOLD_MS = 3000
    # How often a held card is redrawn. Short enough that a level meter reads
    # as one, and well inside the hold so the card never blinks between.
    TICK_SECONDS = 0.2
    TICK_HOLD_MS = 3000
    # How long a parting word stays, long enough to be read.
    DISMISS_MS = 2000
    # How much of a growing text `tail` keeps.
    CARD_CHARS = 128
    # A wedged call must never delay the work it is describing.
    TIMEOUT = 2.0

    # One connection per process, however many notifications it holds.
    _overlay: ClassVar[Overlay] = Overlay()

    def __init__(
        self,
        title: str,
        icon: str = "",
        osd_icon: OsdIcon | None = None,
        channel: NotifyChannel = NotifyChannel.OSD,
        position: OverlayPosition = OverlayPosition.BOTTOM_RIGHT,
    ):
        self.title = title
        self.position = position
        self.icon = icon
        self.osd_icon = osd_icon
        self.channel = channel
        self._started = 0.0
        self._stopped = 0.0

    # ── the two channels ──────────────────────────────────────────

    def _desktop(
        self,
        message: str,
        timeout: int | None,
        urgency: Urgency | None = None,
        actions: Sequence[tuple[str, str]] | None = None,
    ) -> str | None:
        cmd = ["notify-send", self.title, message, "-i", self.icon]
        if timeout:
            cmd.extend(["-t", str(timeout)])
        if urgency:
            cmd.extend(["-u", urgency.value])
        for name, label in actions or ():
            cmd.extend(["-A", f"{name}={label}"])
        log.debug("spawn: %s", " ".join(cmd))
        if actions:
            # notify-send stays up until the popup is activated or expires,
            # then prints the chosen action's name — that is the return value,
            # so a caller asking for actions accepts the wait.
            proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
            return proc.stdout.strip() or None
        subprocess.run(cmd, check=False, stdout=sys.stderr, stderr=sys.stderr)
        return None

    def _card(
        self,
        timeout_ms: int,
        icon: OsdIcon | None,
        *,
        status: Status | None = None,
        clock: str | None = None,
        level: float | None = None,
        text: str = "",
        extract: bool = False,
    ) -> None:
        """Every call carries the whole card; a field left out is drawn empty."""
        chosen = icon or self.osd_icon
        self._overlay.show(
            OverlaySlot.CARD,
            title=self.title,
            icon=chosen.value if chosen else "",
            status=status.label if status else "",
            status_icon=status.icon if status else "",
            status_color=status.color if status else "",
            status_foreground=status.foreground if status else "",
            clock=clock,
            level=level,
            text=text,
            extract=extract,
            timeout_ms=timeout_ms,
            position=self.position,
        )

    # ── what callers use ──────────────────────────────────────────

    def send(
        self,
        message: str,
        timeout: int | None = None,
        *,
        icon: OsdIcon | None = None,
        channel: NotifyChannel | None = None,
        urgency: Urgency | None = None,
        actions: Sequence[tuple[str, str]] | None = None,
        extract: bool = False,
    ) -> str | None:
        """Say something, on this notification's channel or an override.

        Urgency and actions only mean anything to the desktop channel; a card
        has no notion of either. With actions the call blocks for the popup's
        lifetime and returns the clicked action's name, or None. `extract`
        marks the message as a clipped fragment of something longer, which the
        card sets apart from a status."""
        if is_headless():
            log.debug("headless: dropping %r", message)
            return None

        if (channel or self.channel) is NotifyChannel.DESKTOP:
            return self._desktop(message, timeout, urgency, actions)

        self._card(timeout or self.HOLD_MS, icon, text=message, extract=extract)

    def tail(self, message: str) -> str:
        """The end of a growing text, flattened onto one line.

        The end rather than the start, because the interesting part of a text
        still arriving is the part that just arrived. `textwrap.shorten` keeps
        the other end, so it cannot do this job — only its word boundary is
        worth copying, so the line never opens mid-word."""
        flat = " ".join(message.split())
        if len(flat) > self.CARD_CHARS:
            clipped = flat[-self.CARD_CHARS :]
            _, _, rest = clipped.partition(" ")
            flat = f"…{rest}" if rest else clipped

        return flat

    def echo(
        self,
        chunks: Iterator[str],
        *,
        status: Status | Callable[[], Status] | None = None,
        icon: OsdIcon | None = None,
    ) -> Iterator[str]:
        """Pass chunks through untouched, showing the tail of them as they go.

        Wraps the stream rather than the sink, so a caller that only wants to
        watch and a caller that writes somewhere both get the same view. Held
        up by `working`, so the wait for the first token shows too."""
        seen = ""
        with self.working(status, icon=icon, extract=lambda: self.tail(seen)):
            for chunk in chunks:
                seen += chunk
                yield chunk

    @contextmanager
    def working(
        self,
        status: Status | Callable[[], Status] | None,
        *,
        icon: OsdIcon | None = None,
        extract: Callable[[], str] | None = None,
    ) -> Iterator[None]:
        """Hold the card up while the block runs: the status, a clock from
        entry, a pulsing bar, and `extract()` under them on every redraw.

        For a wait with no progress of its own, like a model before its first
        token, which a card drawn once would outlast and blink out of. A
        callable `status` is read on every redraw, for work whose phase moves
        on while the card is held."""
        if is_headless():
            yield
            return

        done = threading.Event()

        def tick() -> None:
            while True:
                self.elapsed(
                    status() if callable(status) else status,
                    icon=icon,
                    extract=extract() if extract else "",
                )
                if done.wait(self.TICK_SECONDS):
                    return

        self.start()
        ticker = threading.Thread(target=tick, daemon=True)
        ticker.start()
        try:
            yield
        finally:
            done.set()
            ticker.join(timeout=self.TIMEOUT)

    def start(self) -> None:
        """Anchor the clock here, so `elapsed` counts from this instant.

        Said rather than inferred: only the caller knows which moment is the
        one worth measuring, and a card put up while the work is still being
        set up would otherwise become the anchor by accident. The stop stamp
        goes first, so a ticker reading the pair mid-call cannot pair a fresh
        anchor with the last run's freeze and read a negative clock."""
        self._stopped = 0.0
        self._started = time.monotonic()

    def freeze(self) -> None:
        """Hold the clock where it stands, leaving the card up.

        For work whose measured part ends before the job does - a recording
        that is over while the transcription behind it still runs."""
        self._stopped = time.monotonic()

    def thaw(self) -> None:
        """Run a frozen clock on from where it was held.

        The anchor moves after the stop stamp clears, so a ticker reading the
        pair mid-call sees the clock jump ahead for one frame, never backwards."""
        if not self._stopped:
            return
        held = time.monotonic() - self._stopped
        self._stopped = 0.0
        self._started += held

    def elapsed(
        self,
        status: Status | None = None,
        timeout: int | None = None,
        *,
        icon: OsdIcon | None = None,
        level: float | None = None,
        extract: str = "",
    ) -> None:
        """Redraw the card with the time since the clock was anchored.

        `status` names the phase the work is in; `extract` is a clipped
        fragment of what it is working on, drawn under the clock."""
        if is_headless():
            return

        # Zero until someone anchors it, and held once frozen: an unanchored
        # clock counting from the first card is what `start` exists to avoid.
        now = self._stopped or time.monotonic()
        self._card(
            timeout or self.TICK_HOLD_MS,
            icon,
            status=status,
            clock=self.stamp(now - self._started if self._started else 0),
            level=None if level is None else min(max(level, 0.0), 1.0),
            text=extract,
            extract=True,
        )

    def playback(
        self,
        heard: float,
        total: float,
        *,
        done: bool,
        status: Status | None = None,
        text: str = "",
        icon: OsdIcon | None = None,
        timeout: int | None = None,
    ) -> None:
        """Redraw the card with how far through a length the work is.

        `done` says the total is final; until then it is what has arrived so
        far, and the clock says so with a trailing ellipsis."""
        if is_headless():
            return

        self._card(
            timeout or self.TICK_HOLD_MS,
            icon,
            status=status,
            clock=f"{self.stamp(heard)} / {self.stamp(total)}{'' if done else '…'}",
            level=min(heard / total, 1.0) if total else 0.0,
            text=text,
        )

    @staticmethod
    def stamp(seconds: float) -> str:
        seconds = int(seconds)

        return f"{seconds // 60:d}:{seconds % 60:02d}"

    def dismiss(self, message: str = "", *, icon: OsdIcon | None = None) -> None:
        """Let it go, after a beat if there is a parting word."""
        self._started = self._stopped = 0.0
        if is_headless():
            return

        if message and self.channel is NotifyChannel.DESKTOP:
            self._desktop(message, None)
            return

        if message:
            self._card(self.DISMISS_MS, icon, text=message)
            return

        self.hide()

    def hide(self) -> None:
        """Take the card down and leave the clock alone, for work that is
        paused rather than over."""
        if is_headless():
            return

        self._overlay.hide(OverlaySlot.CARD)


def silenced() -> bool:
    """Whether swaync would hide a popup now: do-not-disturb is on or an
    inhibitor is registered.

    The same test swaync makes before showing one, so a chime goes quiet
    exactly when its popup does. swaync runs its `scripts` regardless, which
    is why the sound cannot be handed to it. No swaync answers no."""
    cmd = [
        "busctl",
        "--user",
        "call",
        "org.erikreider.swaync.cc",
        "/org/erikreider/swaync/cc",
        "org.erikreider.swaync.cc",
        "GetSubscribeData",
    ]
    log.debug("spawn: %s", " ".join(cmd))
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=1.0, check=False
        )
    except (FileNotFoundError, subprocess.TimeoutExpired) as e:
        log.debug("swaync state unreadable: %s", e)
        return False

    if proc.returncode != 0:
        log.debug("busctl stderr: %s", proc.stderr)
        return False

    # `(bbub) <dnd> <cc_open> <count> <inhibited>`
    fields = proc.stdout.split()

    return len(fields) == 5 and "true" in (fields[1], fields[4])


class ChimeDirection(StrEnum):
    """Rising for something starting, falling for something finished, level for
    something that happened along the way and left the job still running."""

    UP = "up"
    DOWN = "down"
    FLAT = "flat"


def sound_theme() -> str:
    """The sound theme GTK is configured with, which is what libcanberra plays
    from too. `freedesktop` when unset, the spec's own fallback."""
    settings = configparser.ConfigParser(interpolation=None)
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    settings.read(config / "gtk-3.0" / "settings.ini")

    return settings.get("Settings", "gtk-sound-theme-name", fallback="freedesktop")


def sound_file(name: str) -> Path | None:
    """A freedesktop sound name resolved through the configured theme.

    Follows the sound theme spec the way icon names follow the icon theme: the
    theme's own directories, then whatever it `Inherits`, then `freedesktop`,
    so a name the theme lacks degrades to the stock sound instead of nothing."""
    data_home = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    data_dirs = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    roots = [Path(d) / "sounds" for d in [data_home, *data_dirs.split(":")] if d]

    queue = [sound_theme(), "freedesktop"]
    seen: set[str] = set()
    while queue:
        theme = queue.pop(0)
        if theme in seen:
            continue
        seen.add(theme)

        for root in roots:
            index = configparser.ConfigParser(interpolation=None)
            if not index.read(root / theme / "index.theme"):
                continue

            directories = index.get("Sound Theme", "Directories", fallback="stereo")
            for directory in directories.split():
                for extension in (".oga", ".ogg", ".wav"):
                    candidate = root / theme / directory / f"{name}{extension}"
                    if candidate.is_file():
                        return candidate

            inherits = index.get("Sound Theme", "Inherits", fallback="")
            queue[:0] = [t for t in inherits.split(",") if t]

    return None


class Chime:
    """A short alert sound from the desktop's sound theme.

    Direction picks the sound: a rising pair for something starting, its
    falling twin for something finished, a single note for something along the
    way. The files are decoded rather than handed to a theme player, so the
    sound can be spliced into a raw stream as well as played on its own."""

    SOUNDS: ClassVar[dict[ChimeDirection, str]] = {
        ChimeDirection.UP: "device-added",
        ChimeDirection.DOWN: "device-removed",
        ChimeDirection.FLAT: "message",
    }
    # Kokoro's rate, and the one the TTS player is already configured for. A
    # standalone chime has no stream to match, so it just needs to be sane.
    SAMPLE_RATE = 24000
    # A sound this short either plays at once or not at all; a stuck player must
    # not hold up whatever the caller was about to do next.
    TIMEOUT = 5.0

    # Detached players still sounding. Swept on the next call, so a caller that
    # outlives many chimes does not collect a zombie per sound.
    _playing: ClassVar[list[subprocess.Popen[bytes]]] = []

    def __init__(
        self,
        direction: ChimeDirection = ChimeDirection.UP,
        sample_rate: int = SAMPLE_RATE,
        bypass_dnd: bool = False,
    ):
        self.direction = direction
        self.sample_rate = sample_rate
        self.bypass_dnd = bypass_dnd

    def _sound(self) -> Path | None:
        """The file to play, or None when nothing should sound."""
        if is_headless():
            log.debug("headless: no chime")
            return None

        if not self.bypass_dnd and silenced():
            log.debug("do not disturb: no chime")
            return None

        name = self.SOUNDS[self.direction]
        sound = sound_file(name)
        if sound is None:
            log.warning("chime missing: no %s in the sound theme", name)

        return sound

    def pcm(self) -> bytes:
        """The sound as raw s16le mono at `sample_rate`.

        Prepending the result to a synthesis stream keeps playback to a single
        process: no second spawn to race the first, no gap, and it inherits
        whatever the player is already doing about ducking and loudness.

        Empty when headless or silenced, so a caller can splice it in
        unconditionally and get silence rather than a sound nobody is there to
        hear, or wants to."""
        sound = self._sound()
        if sound is None:
            return b""

        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(sound),
            "-f",
            "s16le",
            "-ac",
            "1",
            "-ar",
            str(self.sample_rate),
            "pipe:1",
        ]
        log.debug("spawn: %s", " ".join(cmd))
        try:
            proc = subprocess.run(
                cmd, capture_output=True, timeout=self.TIMEOUT, check=False
            )
        except (FileNotFoundError, subprocess.TimeoutExpired) as e:
            log.warning("chime failed: %s", e)
            return b""

        log.debug("ffmpeg stderr: %s", proc.stderr.decode(errors="replace"))
        if proc.returncode != 0:
            log.warning("chime failed: ffmpeg exited %d", proc.returncode)
            return b""

        return proc.stdout

    def play(self, wait: bool = False) -> None:
        """Play the sound on its own, for a caller with no stream to ride.

        Detached, so the announcement does not delay the thing it announces.
        `wait` is for the callers that need the sound finished before the next
        line runs - suppression about to duck it, or a player about to take the
        sink."""
        sound = self._sound()
        if sound is None:
            return

        cmd = [
            "ffplay",
            "-hide_banner",
            "-loglevel",
            "error",
            "-nodisp",
            "-autoexit",
            str(sound),
        ]
        log.debug("spawn: %s", " ".join(cmd))
        if wait:
            try:
                subprocess.run(
                    cmd, capture_output=True, timeout=self.TIMEOUT, check=False
                )
            except (FileNotFoundError, subprocess.TimeoutExpired) as e:
                log.warning("chime failed: %s", e)

            return

        self._playing[:] = [p for p in self._playing if p.poll() is None]
        try:
            player = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=sys.stderr,
                stderr=sys.stderr,
                start_new_session=True,
            )
        except FileNotFoundError as e:
            log.warning("chime failed: %s", e)
            return

        self._playing.append(player)


def _parent(pid: int) -> int:
    """The ppid field of `/proc/<pid>/stat`, read past the comm parentheses so
    a process named `(a b) c` cannot shift the offsets."""
    try:
        with open(f"/proc/{pid}/stat") as stat:
            return int(stat.read().rpartition(")")[2].split()[1])
    except OSError, IndexError, ValueError:
        return 0


def _terminal() -> str | None:
    """The nearest pty at or above this process.

    A hook or a forked worker is handed pipes, not a terminal, so its own
    descriptors say nothing about where its output is being watched. The
    process that owns the window is up the tree, and its pty is the thing
    worth ringing."""
    pid = os.getpid()
    while pid > 1:
        for fd in (1, 2, 0):
            try:
                target = os.readlink(f"/proc/{pid}/fd/{fd}")
            except OSError:
                continue
            if target.startswith("/dev/pts/"):
                return target
        pid = _parent(pid)

    return None


def bell() -> None:
    """Ring the terminal's own bell.

    The one channel that reaches a terminal rather than the desktop, so it
    marks the right window when the popup is missed - tmux flags the window,
    kitty raises an urgency hint.

    Never stdout, which for a pipe-involved script belongs to the payload and
    would carry the character downstream instead of to the terminal that can
    act on it."""
    for path in ("/dev/tty", _terminal()):
        if not path:
            continue
        try:
            with open(path, "w") as tty:
                tty.write("\a")
                tty.flush()
            return
        except OSError:
            continue

    log.debug("no terminal to ring")
