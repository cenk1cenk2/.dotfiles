#!/usr/bin/env -S sh -c 'd="$(dirname "$0")"; uv sync -q --project "$d" && exec "$d/.venv/bin/python" "$0" "$@"'
"""Bring hyprpm's plugins in line with `plugins` in definitions.lua."""

from __future__ import annotations

import getpass
import logging
import shutil
import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path

import click

from dotlib.cli import create_logger
from lib import Hyprctl


@dataclass(frozen=True)
class Plugin:
    name: str
    url: str


@dataclass(frozen=True)
class Installed:
    url: str
    enabled: dict[str, bool]


class Plugins:
    log = logging.getLogger("plugins")
    STATE = Path("/var/cache/hyprpm")

    def __init__(self, definitions: Path, hypr: Hyprctl, dry_run: bool):
        self._definitions = definitions
        self._hypr = hypr
        self._dry_run = dry_run
        self._state = self.STATE / getpass.getuser()

    def wanted(self) -> list[Plugin]:
        lua = (
            "local definitions = dofile(os.getenv('HYPR_DEFINITIONS')); "
            "local out = {}; "
            "for _, p in ipairs(definitions.plugins or {}) do "
            "out[#out + 1] = p.name .. '\\t' .. p.url "
            "end; "
            "io.write(table.concat(out, '\\n'))"
        )
        proc = self._hypr.run_lua(lua, {"HYPR_DEFINITIONS": str(self._definitions)})
        if proc.returncode != 0:
            raise click.ClickException(
                f"failed to read plugins from definitions.lua: {proc.stderr.strip()}"
            )

        return [Plugin(*line.split("\t")) for line in proc.stdout.splitlines()]

    def installed(self) -> list[Installed]:
        repos = []
        for state in sorted(self._state.glob("*/state.toml")):
            if state.parent.name == "headersRoot":
                continue
            data = tomllib.loads(state.read_text())
            repos.append(
                Installed(
                    url=data["repository"]["url"],
                    enabled={
                        name: table.get("enabled", False)
                        for name, table in data.items()
                        if name != "repository"
                    },
                )
            )

        return repos

    def headers_current(self) -> bool:
        state = self._state / "state.toml"
        version = self._hypr.query("version")
        if version is None:
            raise click.ClickException(
                "Hyprland is not running; hyprpm builds against the running compositor."
            )
        if not state.exists():
            return False

        return tomllib.loads(state.read_text())["state"]["hash"] == version["abiHash"]

    def hyprpm(self, *args: str, confirm: bool = False) -> None:
        if self._dry_run:
            self.log.info("would run: hyprpm %s", " ".join(args))
            return
        self.log.info("hyprpm %s", " ".join(args))
        # add and remove ask "Are you sure? [Y/n]" on stdin; sudo reads its password from the tty.
        proc = subprocess.run(
            ["hyprpm", *args], input="y\n" if confirm else None, text=True, check=False
        )
        if proc.returncode != 0:
            raise click.ClickException(
                f"hyprpm {' '.join(args)} failed with exit {proc.returncode}"
            )

    def sync(self) -> None:
        if shutil.which("hyprpm") is None and not self._dry_run:
            raise click.ClickException(
                "hyprpm is not installed; it comes from pacman/hyprland.txt."
            )

        wanted = self.wanted()
        wanted_urls = {plugin.url for plugin in wanted}
        # Before update, which would otherwise rebuild repositories about to go.
        for repo in self.installed():
            if repo.url not in wanted_urls:
                self.hyprpm("remove", repo.url, confirm=True)

        if not self.headers_current():
            self.hyprpm("update")

        urls = {repo.url for repo in self.installed()}
        for plugin in wanted:
            if plugin.url not in urls:
                self.hyprpm("add", plugin.url, confirm=True)

        names = {plugin.name for plugin in wanted}
        enabled = {
            name: on for repo in self.installed() for name, on in repo.enabled.items()
        }
        for name in sorted(names):
            if name not in enabled and not self._dry_run:
                raise click.ClickException(
                    f"{name} is not a plugin of any added repository"
                )
            if not enabled.get(name):
                self.hyprpm("enable", name)
        for name, on in sorted(enabled.items()):
            if name not in names and on:
                self.hyprpm("disable", name)

        self.hyprpm("reload", "-n")


@click.command(context_settings={"help_option_names": ["-h", "--help"]})
@click.option(
    "--definitions", type=click.Path(path_type=Path), help="Path to definitions.lua."
)
@click.option(
    "-n",
    "--dry-run",
    is_flag=True,
    help="Print the hyprpm commands instead of running them.",
)
@click.option("-v", "--verbose", is_flag=True, help="Show subprocess traces.")
def cmd_sync(definitions: Path | None, dry_run: bool, verbose: bool) -> None:
    create_logger(verbose, name="plugins")
    Plugins(
        definitions=definitions
        or Path(__file__).resolve().parent.parent / "definitions.lua",
        hypr=Hyprctl(),
        dry_run=dry_run,
    ).sync()


Plugins.cli = cmd_sync

if __name__ == "__main__":
    Plugins.cli()
