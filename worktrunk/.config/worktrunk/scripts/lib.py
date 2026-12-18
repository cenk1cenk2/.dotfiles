"""Shared plumbing for the worktrunk subcommands: logging, commands, git, and the model call with its validated JSON reply."""

import logging
import shlex
import subprocess
from pathlib import Path

import click
from jinja2 import Environment, FileSystemLoader, StrictUndefined
from pydantic import BaseModel, ValidationError
from rich.console import Console
from rich.logging import RichHandler

HERE = Path(__file__).resolve().parent
PROFILE = "kilic/cheap"

templates = Environment(
    loader=FileSystemLoader(HERE), undefined=StrictUndefined, trim_blocks=True, keep_trailing_newline=True
)

console = Console(stderr=True)
log = logging.getLogger("worktrunk")


def setup(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(message)s",
        handlers=[RichHandler(console=console, show_time=False, show_path=False, markup=True)],
    )


def run(command: list[str], stdin: str | None = None) -> str:
    """Run a command, showing its output only with -v, and raise with that output when it fails."""
    log.debug("$ %s", shlex.join(command))
    result = subprocess.run(command, input=stdin, capture_output=True, text=True, check=False)
    if result.stderr and log.isEnabledFor(logging.DEBUG):
        console.print(result.stderr.rstrip(), style="dim", markup=False, highlight=False)
    if result.returncode:
        raise click.ClickException(f"{shlex.join(command)} failed:\n{result.stderr.strip() or result.stdout.strip()}")

    return result.stdout


def git(*args: str) -> str:
    return run(["git", *args])


def probe(*args: str) -> str:
    """Run a git query whose failure is an answer, not an error."""
    return subprocess.run(["git", *args], capture_output=True, text=True, check=False).stdout.strip()


def truncate(text: str, limit: int) -> str:
    """Cut on a line boundary and say so, so the model knows the input is partial."""
    if len(text) <= limit:
        return text
    kept = text[:limit].rsplit("\n", 1)[0]

    return f"{kept}\n[truncated: {text.count(chr(10)) - kept.count(chr(10))} more lines not shown]\n"


def ask[T: BaseModel](prompt: str, skills: str, schema: type[T], **values: str) -> T:
    """Render `<prompt>.md.j2` with the values, run it with the skills `<skills>.json` loads, and validate the JSON reply."""
    rendered = templates.get_template(f"{prompt}.md.j2").render(values)
    with console.status(f"Asking [bold]{PROFILE}[/bold]"):
        reply = run(
            ["hyprpilot", "--config-profile", "personal", "--with-config", str(HERE / f"{skills}.json"), PROFILE],
            stdin=rendered,
        )
    log.debug("Reply:\n%s", reply)
    body = "\n".join(line for line in reply.splitlines() if not line.lstrip().startswith("```"))
    try:
        return schema.model_validate_json(body)
    except ValidationError as error:
        raise click.ClickException(f"the model reply failed validation:\n{error}\n\nReply:\n{reply}") from None


def validate[T: BaseModel](schema: type[T], **values: object) -> T:
    """Validate a command's inputs before it runs."""
    try:
        return schema.model_validate(values)
    except ValidationError as error:
        raise click.ClickException(f"refusing to run with invalid input:\n{error}") from None
