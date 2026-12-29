#!/usr/bin/env -S sh -c 'd="$(dirname "$0")"; uv sync -q --project "$d" && exec "$d/.venv/bin/python" "$0" "$@"'

from __future__ import annotations

import base64
import html
import logging
import re
import subprocess
import sys
import time
from enum import StrEnum
from pathlib import Path
from typing import ClassVar

from deck import NO_OVERRIDE, Key, Override, Plugin, command, icon
from hyprland import Focus, Hyprland
from speech import Session, SpeechPlugin
from dotlib import agents
from dotlib.microphone import Capturing


class Action(StrEnum):
    WAITING = "dev.kilic.agents.waiting"
    SESSIONS = "dev.kilic.agents.sessions"
    PICKER = "dev.kilic.agents.picker"


class AgentKey(Key):
    pass


class AgentsPlugin(Plugin):
    """Stream Deck plugin for coding agents running in tmux.

    `waiting` keys show the agents the notify hook flagged: the left one the
    selected agent, the right one the whole queue. `sessions` finds every
    agent running in a tmux pane, flagged or not, and cycles through them.
    `picker` opens the rofi picker over the same agents."""

    NOTIFY = Path.home() / ".config/wayland/scripts/notify.py"
    PICKER = Path.home() / ".config/hypr/scripts/agents.py"
    # Amp's desktop app dictates on its own: Ctrl+Shift+D starts recording, and
    # Enter stops it and sends.
    AMP = "amp-desktop"
    ICONS = Path.home() / ".config/opendeck/plugins/dev.kilic.agents.sdPlugin/icons"
    SAMPLE_SECONDS = 1.0
    AGENTS_SECONDS = 2.0
    WALK_SECONDS = 15.0
    URGENT = "#e06c75"
    RECORDING = "#e5c07b"
    PICKER_TILE = "#c678dd"
    WAITING_TILE = "#d19a66"
    SESSIONS_TILE = "#56b6c2"
    # Simple Icons marks (CC0) in icons/agents/, by hook vendor.
    VENDORS: ClassVar[dict[str, str]] = {
        "Claude Code": "claude",
        "Codex": "openai",
        "OpenCode": "opencode",
        "Amp": "amp",
    }
    KEY = AgentKey

    log = logging.getLogger("agents-deck")

    def __init__(self, ws):
        super().__init__(ws)
        self.waiting: list[dict] = []
        # The waiting agent the left key shows, by pane and alarm time; the
        # right key moves it along the queue.
        self.selected: tuple | None = None
        self.agents: list[dict] = []
        self.panes: dict[str, dict] | None = None
        self.panes_at = 0.0
        self.found: dict[str, dict] = {}
        self.walked_pids: set[int] = set()
        self.walked_at = 0.0
        self.waiting_changed: int | None = None
        self.last_seen: str | None = None
        self.next_sample = 0.0
        self.next_agents = 0.0
        self.hypr = Hyprland()
        self.focus = Focus(self.hypr)
        self.windows: list[dict] = []
        self.windows_read = -1
        # Amp dictating is Amp holding a capture stream open, however the take
        # was started, so the key never trusts its own memory of it.
        self.capturing = Capturing()
        # The picker's tile, and the same in the STT keys' live yellow for while
        # Amp records; built once, since the deck redraws every poll.
        picker = (self.ICONS / "picker.svg").read_text()
        self.picker_images = (
            self.uri(picker),
            self.uri(picker.replace(self.PICKER_TILE, self.RECORDING)),
        )

    def poll(self) -> None:
        actions = {key.action for key in self.keys.values()}
        now = time.monotonic()
        if Action.WAITING in actions and now >= self.next_sample:
            self.sample_waiting()
            self.next_sample = now + self.SAMPLE_SECONDS
        if Action.SESSIONS in actions and now >= self.next_agents:
            self.agents = self.find_agents()
            self.next_agents = now + self.AGENTS_SECONDS

    @staticmethod
    def uri(svg: str) -> str:
        return f"data:image/svg+xml;base64,{base64.b64encode(svg.encode()).decode()}"

    def image(self, context: str, key: AgentKey) -> str | None:
        match key.action:
            case Action.WAITING:
                return self.agent_image(key)
            case Action.SESSIONS:
                return self.sessions_image()
            case Action.PICKER:
                return self.picker_images[self.AMP in self.capturing]

        return None

    def look(self, context: str, key: AgentKey) -> tuple[int, str]:
        return 0, ""

    def press(self, context: str, key: AgentKey) -> None:
        match key.action:
            case Action.SESSIONS:
                self.switch(1)
            case Action.PICKER:
                self.dictate()
            case Action.WAITING if key.settings["slot"] == 1:
                self.cycle()
            case Action.WAITING if (entry := self.agent(key)) is not None:
                if entry.get("pane"):
                    self.spawn([str(self.NOTIFY), "focus", "--pane", entry["pane"]])
                elif entry.get("url"):
                    self.spawn([str(self.NOTIFY), "focus", "--url", entry["url"]])
                self.dismiss(entry)

    def holds(self, key: AgentKey) -> bool:
        return True

    def hold_status(self, key: AgentKey) -> str | None:
        match key.action:
            case Action.SESSIONS:
                return "previous"
            case Action.PICKER:
                return "agents"

        return "dismiss all" if key.settings["slot"] == 1 else "dismiss"

    def hold(self, context: str, key: AgentKey) -> None:
        if key.action == Action.PICKER and self.AMP in self.capturing:
            return self.amp_toggle()
        if key.action == Action.PICKER:
            return self.spawn([str(self.PICKER), "pick"])
        if key.action == Action.SESSIONS:
            return self.switch(-1)
        if key.settings["slot"] == 1:
            self.edit_waiting(lambda w: False)
            self.render()
        elif (entry := self.agent(key)) is not None:
            self.dismiss(entry)

    def find_agents(self) -> list[dict]:
        """Every tmux pane with an agent anywhere in its process tree.

        The walk reads all of /proc, so it runs only when the panes change or
        every WALK_SECONDS, to catch an agent started in an existing pane; in
        between, the agents already found are only checked to be alive."""
        panes = self.tmux_panes()
        if panes is None:
            return self.agents

        pids = {pane["pid"] for pane in panes.values()}
        now = time.monotonic()
        if pids != self.walked_pids or now - self.walked_at >= self.WALK_SECONDS:
            self.found = agents.walk(panes)
            self.walked_pids, self.walked_at = pids, now
        else:
            self.found = {
                pane: agent
                for pane, agent in self.found.items()
                if pane in panes and agents.alive(agent["pid"], agent["name"])
            }

        return agents.joined(agents.running(panes, self.found), self.app_windows())

    def app_windows(self) -> list[dict]:
        """Agent apps' own windows and Amp's threads in them. Clients are
        re-listed only after Hyprland reported a window change, so a quiet
        desktop costs no request; the threads are re-read every time."""
        if self.focus.windows != self.windows_read:
            self.windows_read = self.focus.windows
            self.windows = self.hypr.query("clients") or []

        return [
            {**w, "seen": agents.on_screen(w, self.focus.address, self.focus.title)}
            for w in agents.windows(self.windows, None)
        ]

    def show(self, agent: dict) -> None:
        """Bring an app entry on screen: a thread through its URL, waiting for
        it so a paste that follows lands there, else its window."""
        if agent.get("url"):
            self.log.info("spawn: %s focus --url %s", self.NOTIFY, agent["url"])
            subprocess.run(
                [str(self.NOTIFY), "focus", "--url", agent["url"]],
                stdin=subprocess.DEVNULL,
                stdout=sys.stderr,
                stderr=sys.stderr,
                timeout=10,
                check=False,
            )
        else:
            self.raise_window(agent["window"])

    def raise_window(self, address: str) -> None:
        self.hypr.dispatch(f'hl.dsp.focus({{ window = "address:{address}" }})')

    def override(self, key: AgentKey) -> Override:
        if key.action != Action.PICKER:
            return NO_OVERRIDE
        if self.AMP in self.capturing:
            return Override(press="amp", hold="amp")
        if self.focus.window_class == self.AMP:
            return Override(press="amp")

        return NO_OVERRIDE

    def amp_toggle(self) -> None:
        """Stop and send Amp's take wherever focus is, or start one in the
        focused Amp window.
        speech.py does both, so the room is quieted for the take and handed
        back when Amp stops recording, however that happens."""
        self.spawn([*SpeechPlugin.SPEECH, "stt", "toggle"])

    def dictate(self) -> None:
        """Land the take being recorded in the current agent, as agents mode's
        dictate does: focus its pane, then stop the take with a submitted paste.

        The take keeps the enrichment it was started with, since a stop
        override replaces it either way. With nothing recording this opens
        the picker, as a hold does. With Amp's desktop app in focus, one press
        starts Amp's own dictation and the next stops it and sends."""
        if self.AMP in self.capturing or self.focus.window_class == self.AMP:
            return self.amp_toggle()

        state = SpeechPlugin.status(Session.STT)
        self.agents = self.find_agents()
        found = self.current_agent()
        if state is None or found is None:
            return self.spawn([str(self.PICKER), "pick"])
        enrich = " --enrich" if state.get("enrich") else ""
        if not found[0]["pane"]:
            # An app window takes the paste where it lands, once focused.
            self.show(found[0])
            return self.spawn(
                [
                    *SpeechPlugin.SPEECH,
                    "stt",
                    "toggle",
                    "--output",
                    "paste",
                    "--submit",
                    *enrich.split(),
                ]
            )

        self.spawn(
            [
                *SpeechPlugin.SPEECH[:2],
                f'{self.NOTIFY} focus --pane "$1"'
                f" && ~/.config/wayland/scripts/speech.py stt toggle --output paste --submit{enrich}",
                "zsh",
                found[0]["pane"],
            ]
        )

    def switch(self, step: int) -> None:
        """Focus the next (or previous) agent after the one on screen."""
        if (target := agents.step(self.agents, step)) is None:
            return
        if target["pane"]:
            self.spawn([str(self.NOTIFY), "focus", "--pane", target["pane"]])
        else:
            self.show(target)
        self.next_agents = time.monotonic() + 0.3

    def current_agent(self) -> tuple[dict, int] | None:
        """The agent on screen, else the one last on screen, else the first.

        Remembering the last one keeps the key steady while another app has
        focus, instead of falling back to tmux's order."""
        if not self.agents:
            return None
        for index, agent in enumerate(self.agents):
            if agent["seen"]:
                self.last_seen = agent["pane"] or agent.get("url") or agent["window"]
                return agent, index
        for index, agent in enumerate(self.agents):
            if (agent["pane"] or agent.get("url") or agent["window"]) == self.last_seen:
                return agent, index

        return self.agents[0], 0

    def tmux_panes(self) -> dict[str, dict] | None:
        """One `list-panes` shared by both key kinds within a poll."""
        if time.monotonic() - self.panes_at < self.SAMPLE_SECONDS / 2:
            return self.panes
        self.panes = agents.tmux_panes()
        self.panes_at = time.monotonic()

        return self.panes

    def edit_waiting(self, keep) -> None:
        """Rewrite the waiting list, keeping what `keep` says."""
        kept = agents.edit_waiting(lambda waiting: [w for w in waiting if keep(w)])
        self.waiting = sorted(kept, key=lambda w: (not w.get("urgent"), w.get("at", 0)))

    def sample_waiting(self) -> None:
        """Re-read the hook's list when it changed, and prune it while it has
        entries; with nothing waiting this costs one stat and no process."""
        try:
            changed = agents.WAITING.stat().st_mtime_ns
        except OSError:
            self.waiting = []
            return
        if changed == self.waiting_changed and not self.waiting:
            return

        panes = (
            self.tmux_panes()
            if self.waiting or changed != self.waiting_changed
            else None
        )

        self.edit_waiting(lambda entry: not agents.stale(entry, panes))
        try:
            self.waiting_changed = agents.WAITING.stat().st_mtime_ns
        except OSError:
            self.waiting_changed = None

    @staticmethod
    def identity(entry: dict) -> tuple:
        return entry.get("pane"), entry.get("at")

    def agent(self, key: AgentKey) -> dict | None:
        """The selected agent for the left key; the right key shows the queue."""
        if key.settings["slot"] != 0 or not self.waiting:
            return None

        return next(
            (w for w in self.waiting if self.identity(w) == self.selected),
            self.waiting[0],
        )

    @staticmethod
    def terminal(x: int, y: int, size: int, opacity: float) -> str:
        """The theme's terminal icon as an `<image>`, or nothing without one.

        Nothing rather than a crash: a theme mid-reinstall when the plugin
        starts would otherwise take every key down until OpenDeck restarts."""
        if (path := icon("utilities-terminal")) is None:
            return ""
        try:
            data = base64.b64encode(path.read_bytes()).decode()
        except OSError:
            return ""
        mime = "image/svg+xml" if path.suffix == ".svg" else "image/png"

        return (
            f'<image href="data:{mime};base64,{data}" x="{x}" y="{y}"'
            f' width="{size}" height="{size}" opacity="{opacity}"/>'
        )

    def mark(self, entry: dict) -> str | None:
        vendor = self.VENDORS.get(entry.get("vendor", ""), "claude")
        found = re.search(
            r' d="([^"]+)"', (self.ICONS / f"agents/{vendor}.svg").read_text()
        )

        return found[1] if found else None

    def queue_image(self) -> str:
        """The whole queue in brief: a count, then a mark and project per row.

        The row the left key shows is banded, and the three rows drawn always
        include it, so cycling past the third agent scrolls the list."""
        waiting = self.waiting
        if not waiting:
            return self.uri(
                '<svg xmlns="http://www.w3.org/2000/svg" width="144" height="144" viewBox="0 0 144 144">'
                '<rect width="144" height="144" fill="#17191e"/>'
                # Each card blanks the key behind it before drawing, so the
                # stack reads as solid cards rather than overlapping ghosts.
                + "".join(
                    f'<rect x="{x + 4}" y="{y + 6}" width="48" height="44" rx="6" fill="#17191e"/>'
                    + self.terminal(x, y, 56, opacity)
                    for x, y, opacity in ((60, 38, 0.12), (50, 50, 0.2), (40, 62, 0.3))
                )
                + "</svg>"
            )

        colour = (
            self.URGENT if any(w.get("urgent") for w in waiting) else self.WAITING_TILE
        )
        selected = self.agent(AgentKey(Action.WAITING, {"slot": 0}))
        index = waiting.index(selected) if selected in waiting else 0
        start = max(0, min(index - 1, len(waiting) - 3))
        rows = ""
        for i, entry in enumerate(waiting[start : start + 3]):
            y = 44 + i * 33
            if entry is selected:
                rows += f'<rect y="{y - 4}" width="144" height="33" fill="#17191e" fill-opacity="0.22"/>'
            project = entry.get("directory") or "?"
            if len(project) > 8:
                project = project[:7] + "…"
            if mark := self.mark(entry):
                rows += (
                    f'<g transform="translate(8 {y}) scale(1.1667)" fill="#17191e">'
                    f'<path d="{mark}"/></g>'
                )
            rows += (
                f'<text x="40" y="{y + 22}" font-family="Liberation Sans" font-size="22"'
                f' font-weight="bold" fill="#17191e">{html.escape(project)}</text>'
            )

        return self.uri(
            '<svg xmlns="http://www.w3.org/2000/svg" width="144" height="144" viewBox="0 0 144 144">'
            '<rect width="144" height="144" fill="#17191e"/>'
            f'<rect y="36" width="144" height="108" fill="{colour}"/>'
            '<text x="72" y="28" font-family="Liberation Sans" font-size="24" font-weight="bold"'
            f' fill="#e5e5e5" text-anchor="middle">{len(waiting)} waiting</text>{rows}</svg>'
        )

    def agent_image(self, key: AgentKey) -> str:
        """The waiting agent's mark over its project name, in big type.

        A dark key with a faint terminal while nothing waits in this slot."""
        if key.settings["slot"] == 1:
            return self.queue_image()

        entry = self.agent(key)
        if entry is None:
            return self.uri(
                '<svg xmlns="http://www.w3.org/2000/svg" width="144" height="144" viewBox="0 0 144 144">'
                '<rect width="144" height="144" fill="#17191e"/>'
                + self.terminal(40, 52, 64, 0.3)
                + "</svg>"
            )

        colour = self.URGENT if entry.get("urgent") else self.WAITING_TILE
        mark = self.mark(entry)
        project = entry.get("directory") or "?"
        if len(project) > 12:
            project = project[:11] + "…"
        size = min(26, round(230 / max(len(project), 1)))
        profile = html.escape(entry.get("profile") or "")

        return self.uri(
            '<svg xmlns="http://www.w3.org/2000/svg" width="144" height="144" viewBox="0 0 144 144">'
            '<rect width="144" height="144" fill="#17191e"/>'
            f'<rect y="36" width="144" height="108" fill="{colour}"/>'
            '<text x="72" y="28" font-family="Liberation Sans" font-size="24"'
            f' font-weight="bold" fill="#e5e5e5" text-anchor="middle">{profile}</text>'
            + (
                f'<g transform="translate(50 44) scale(1.8333)" fill="#17191e"><path d="{mark}"/></g>'
                if mark
                else ""
            )
            + f'<text x="72" y="130" font-family="Liberation Sans" font-size="{size}" font-weight="bold"'
            f' fill="#17191e" text-anchor="middle">{html.escape(project)}</text></svg>'
        )

    def sessions_image(self) -> str:
        found = self.current_agent()
        if found is None:
            svg = (
                '<svg xmlns="http://www.w3.org/2000/svg" width="144" height="144" viewBox="0 0 144 144">'
                '<rect width="144" height="144" fill="#17191e"/>'
                + self.terminal(40, 52, 64, 0.3)
                + "</svg>"
            )
            return (
                f"data:image/svg+xml;base64,{base64.b64encode(svg.encode()).decode()}"
            )
        agent, index = found
        mark = re.search(
            r' d="([^"]+)"', (self.ICONS / f"agents/{agent['vendor']}.svg").read_text()
        )
        project = agent["project"]
        if len(project) > 12:
            project = project[:11] + "…"
        size = min(26, round(230 / max(len(project), 1)))
        header = f"{index + 1}/{len(self.agents)}"
        if agent["profile"]:
            header += f" {agent['profile']}"
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="144" height="144" viewBox="0 0 144 144">'
            '<rect width="144" height="144" fill="#17191e"/>'
            f'<rect y="36" width="144" height="108" fill="{self.SESSIONS_TILE}"/>'
            '<text x="72" y="28" font-family="Liberation Sans" font-size="22" font-weight="bold"'
            f' fill="#e5e5e5" text-anchor="middle">{html.escape(header)}</text>'
            + (
                f'<g transform="translate(50 44) scale(1.8333)" fill="#17191e"><path d="{mark[1]}"/></g>'
                if mark
                else ""
            )
            + f'<text x="72" y="130" font-family="Liberation Sans" font-size="{size}" font-weight="bold"'
            f' fill="#17191e" text-anchor="middle">{html.escape(project)}</text></svg>'
        )

        return f"data:image/svg+xml;base64,{base64.b64encode(svg.encode()).decode()}"

    def cycle(self) -> None:
        """Select the next waiting agent after the current one, wrapping."""
        if not self.waiting:
            return
        current = self.agent(AgentKey(Action.WAITING, {"slot": 0}))
        index = self.waiting.index(current) if current in self.waiting else -1
        self.selected = self.identity(self.waiting[(index + 1) % len(self.waiting)])
        self.render()

    def dismiss(self, entry: dict) -> None:
        self.edit_waiting(lambda w: w != entry)
        self.render()


if __name__ == "__main__":
    command(AgentsPlugin)()
