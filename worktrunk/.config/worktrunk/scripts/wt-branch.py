#!/usr/bin/env -S sh -c 'd="$(dirname "$0")"; uv sync -q --frozen --project "$d" && exec "$d/.venv/bin/python" "$0" "$@"'
"""Branch off the work in the tree, named by the model with the git-branch skill.

Worktrunk runs this as the `wt branch` alias. Any arguments are a naming hint."""

import subprocess
from typing import Annotated

import click
from pydantic import AfterValidator, BaseModel, StringConstraints

from lib import ask, git, log, probe, run, setup, truncate


def new_branch(name: str) -> str:
    if subprocess.run(["git", "check-ref-format", "--branch", name], capture_output=True, check=False).returncode:
        raise ValueError(f"not a valid branch name: {name}")
    if probe("rev-parse", "--verify", "--quiet", f"refs/heads/{name}"):
        raise ValueError(f"branch already exists: {name}")

    return name


class Branch(BaseModel):
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100), AfterValidator(new_branch)
    ]


@click.command(context_settings={"ignore_unknown_options": True})
@click.option("-v", "--verbose", is_flag=True, help="Show the model and command output.")
@click.argument("hint", nargs=-1)
def main(verbose: bool, hint: tuple[str, ...]) -> None:
    setup(verbose)
    if probe("rev-parse", "--absolute-git-dir") != probe("rev-parse", "--path-format=absolute", "--git-common-dir"):
        raise click.ClickException(
            "this is a linked worktree, whose path follows its branch; run this from the main checkout"
        )

    current = probe("branch", "--show-current")
    log.info("Naming a branch off [bold]%s[/bold] with git-branch", current or "detached HEAD")
    branch = ask(
        "wt-branch",
        "wt-branch",
        Branch,
        hint=" ".join(hint),
        current=current or "detached",
        branches=git(
            "for-each-ref",
            "--sort=-committerdate",
            "--count=30",
            "--format=%(refname:short)",
            "refs/heads",
            "refs/remotes",
        ),
        status=git("status", "--short"),
        diff=truncate(probe("diff", "HEAD"), 40000),
    )

    log.info("Creating [bold]%s[/bold]", branch.name)
    run(["git", "switch", "-c", branch.name])
    log.info("Switched to [bold green]%s[/bold green]", branch.name)


if __name__ == "__main__":
    main()
