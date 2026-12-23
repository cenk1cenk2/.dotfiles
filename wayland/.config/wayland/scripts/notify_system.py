#!/usr/bin/env -S sh -c 'd="$(dirname "$0")"; uv sync -q --project "$d" && exec "$d/.venv/bin/python" "$0" "$@"'

from __future__ import annotations

import logging
import subprocess
import sys
from typing import ClassVar

import click
from dotlib.cli import create_logger
from gi.repository import Gio, GLib


class SystemNotifications:
    """Shows what system services broadcast on the system bus as desktop
    notifications.

    The signal is the one `systembus-notify` defined, which `earlyoom -n`
    sends: a title and a body. `notify-system` appends notify-send options as
    further strings."""

    INTERFACE: ClassVar[str] = "net.nuetzlich.SystemNotifications"
    MEMBER: ClassVar[str] = "Notify"
    # Any local process can broadcast, so only options that describe the popup
    # pass. The remaining notify-send ones print or wait for an answer, which a
    # signal cannot carry back.
    OPTIONS: ClassVar[tuple[str, ...]] = (
        "--urgency=",
        "--expire-time=",
        "--app-name=",
        "--icon=",
        "--app-icon=",
        "--category=",
        "--hint=",
    )
    FLAGS: ClassVar[tuple[str, ...]] = ("--transient",)
    # For a sender that gave no options, which is an alert such as earlyoom's.
    ALERT: ClassVar[tuple[str, ...]] = (
        "--app-name=system",
        "--urgency=critical",
        "--icon=dialog-warning",
    )
    log: ClassVar[logging.Logger] = logging.getLogger("notify-system")

    def show(self, title: str, body: str, options: list[str]) -> bool:
        cmd = ["notify-send", *options, "--", title, body]
        self.log.debug("spawn: %s", " ".join(cmd))
        try:
            proc = subprocess.run(
                cmd, stdout=sys.stderr, stderr=sys.stderr, timeout=10, check=False
            )
        except subprocess.TimeoutExpired:
            self.log.error("notify-send timed out: %s", title)
            return False

        return proc.returncode == 0

    def receive(
        self,
        _connection: Gio.DBusConnection,
        sender: str,
        _path: str,
        _interface: str,
        _signal: str,
        parameters: GLib.Variant,
    ) -> None:
        fields = parameters.unpack()
        if not fields or not all(isinstance(field, str) for field in fields):
            self.log.warning("bad message from %s: %r", sender, fields)
            return

        title, body, *extra = (*fields, "") if len(fields) == 1 else fields
        options = [
            option
            for option in extra
            if option in self.FLAGS or option.startswith(self.OPTIONS)
        ]
        if dropped := [option for option in extra if option not in options]:
            self.log.warning("ignored from %s: %r", sender, dropped)

        self.log.info("%s: %s", title, body)
        # A bad option value fails the whole popup, and the alert matters more.
        if not self.show(title, body, options or [*self.ALERT]) and options:
            self.show(title, body, [*self.ALERT])

    def serve(self) -> None:
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
        bus.signal_subscribe(
            None,
            self.INTERFACE,
            self.MEMBER,
            None,
            None,
            Gio.DBusSignalFlags.NONE,
            self.receive,
        )
        self.log.info("listening for %s.%s", self.INTERFACE, self.MEMBER)
        GLib.MainLoop().run()

    # ── CLI ───────────────────────────────────────────────────────

    @click.group(context_settings={"help_option_names": ["-h", "--help"]})
    @click.option("-v", "--verbose", is_flag=True, help="Enable debug logging.")
    def cli(verbose: bool):
        """Desktop notifications from system services."""
        create_logger(verbose)

    @cli.command("serve")
    def cmd_serve():
        """Run the listener."""
        SystemNotifications().serve()


if __name__ == "__main__":
    SystemNotifications.cli()
