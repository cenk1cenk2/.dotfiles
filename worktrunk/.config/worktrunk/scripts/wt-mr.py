#!/usr/bin/env -S sh -c 'd="$(dirname "$0")"; uv sync -q --frozen --project "$d" && exec "$d/.venv/bin/python" "$0" "$@"'
"""Open or update the merge/pull request for the current branch.

Without an open request the model writes a new title, description and squash decision with the forge's create skill, and glab or gh creates it. With one, the model rewrites its current title and description for the branch as it is now, and glab or gh replaces them, leaving the merge options alone. Worktrunk runs this as the `wt mr` alias."""

import json
from typing import Annotated, Literal

import click
from pydantic import AfterValidator, BaseModel, PositiveInt, StrictBool, StringConstraints

from lib import ask, git, log, probe, run, setup, truncate, validate

FORGES = {"github.com": ("github", "github-pr-create"), "gitlab": ("gitlab", "gitlab-mr-create")}

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


def ascii_only(value: str) -> str:
    if not value.isascii():
        raise ValueError("must be pure ASCII")

    return value


Title = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120), AfterValidator(ascii_only)
]


class Existing(BaseModel):
    number: PositiveInt
    url: Text
    title: str
    description: str


class Rewrite(BaseModel):
    title: Title
    description: Text


class Proposal(Rewrite):
    squash: StrictBool


class Create(Proposal):
    forge: Literal["github", "gitlab"]
    branch: Text
    target: Text

    def command(self) -> list[str]:
        if self.forge == "gitlab":
            return [
                "glab",
                "mr",
                "create",
                "--yes",
                "--source-branch",
                self.branch,
                "--target-branch",
                self.target,
                "--title",
                self.title,
                "--description",
                self.description,
                "--remove-source-branch",
                f"--squash-before-merge={str(self.squash).lower()}",
            ]

        return [
            "gh",
            "pr",
            "create",
            "--head",
            self.branch,
            "--base",
            self.target,
            "--title",
            self.title,
            "--body",
            self.description,
        ]


class Update(Rewrite):
    forge: Literal["github", "gitlab"]
    number: PositiveInt

    def command(self) -> list[str]:
        """Replace only the title and description; glab's merge-option flags toggle, so they stay out."""
        if self.forge == "gitlab":
            return [
                "glab",
                "mr",
                "update",
                str(self.number),
                "--yes",
                "--title",
                self.title,
                "--description",
                self.description,
            ]

        return ["gh", "pr", "edit", str(self.number), "--title", self.title, "--body", self.description]


def find_open(forge: str, branch: str) -> Existing | None:
    if forge == "gitlab":
        found = [
            {"number": i["iid"], "url": i["web_url"], "title": i["title"], "description": i.get("description") or ""}
            for i in json.loads(run(["glab", "mr", "list", "--source-branch", branch, "--output", "json"]) or "[]")
        ]
    else:
        found = [
            {"number": i["number"], "url": i["url"], "title": i["title"], "description": i.get("body") or ""}
            for i in json.loads(
                run(["gh", "pr", "list", "--head", branch, "--state", "open", "--json", "number,url,title,body"])
                or "[]"
            )
        ]
    if len(found) > 1:
        raise click.ClickException(f"{branch} has {len(found)} open requests: {', '.join(i['url'] for i in found)}")

    return validate(Existing, **found[0]) if found else None


@click.command()
@click.option("-v", "--verbose", is_flag=True, help="Show the model and command output.")
def main(verbose: bool) -> None:
    setup(verbose)
    remote = probe("remote", "get-url", "origin")
    if not remote:
        raise click.ClickException("this repository has no origin remote")
    match = next((forge for host, forge in FORGES.items() if host in remote), None)
    if match is None:
        raise click.ClickException(f"origin is neither github nor gitlab: {remote}")
    forge, skill = match

    branch = probe("branch", "--show-current")
    target = (probe("symbolic-ref", "--short", "refs/remotes/origin/HEAD") or "origin/main").removeprefix("origin/")
    if not branch or branch == target:
        raise click.ClickException(f"check out a work branch first, not {branch or 'a detached HEAD'}")

    run(["git", "fetch", "--quiet", "origin", target])
    ahead = git("rev-list", f"origin/{target}..HEAD").split()
    if not ahead:
        raise click.ClickException(f"{branch} has no commits ahead of {target}")
    log.info("[bold]%s[/bold] is %d commit(s) ahead of [bold]%s[/bold]", branch, len(ahead), target)

    probe("fetch", "--quiet", "origin", branch)
    previous = probe("rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{branch}")

    log.info("Pushing [bold]%s[/bold] to origin", branch)
    run(["git", "push", "--set-upstream", "origin", "HEAD"])
    if probe("rev-parse", "@{upstream}") != probe("rev-parse", "HEAD"):
        raise click.ClickException(f"{branch} on origin does not match HEAD after the push")

    context = {
        "skill": skill,
        "forge": forge,
        "branch": branch,
        "target": target,
        "commits": git("log", "--reverse", "--format=- %s%n%b", f"origin/{target}..HEAD"),
        "diffstat": git("diff", "--stat", f"origin/{target}...HEAD"),
        "diff": truncate(git("diff", f"origin/{target}...HEAD"), 60000),
    }

    existing = find_open(forge, branch)
    if existing is not None:
        changed = bool(previous) and previous != probe("rev-parse", "HEAD")
        log.info(
            "Rewriting the open %s request [bold]%s[/bold] with %s, %s",
            forge,
            existing.url,
            skill,
            f"changed since {previous[:12]}" if changed else "nothing new pushed since it was written",
        )
        rewrite = ask(
            "wt-mr-update",
            "wt-mr",
            Rewrite,
            url=existing.url,
            title=existing.title,
            description=existing.description,
            previous=previous[:12] if changed else "",
            changed_commits=git("log", "--reverse", "--format=- %s%n%b", f"{previous}..HEAD") if changed else "",
            changed_diff=truncate(git("diff", f"{previous}..HEAD"), 30000) if changed else "",
            **context,
        )
        update = validate(Update, forge=forge, number=existing.number, **rewrite.model_dump())
        log.info("Title: [bold]%s[/bold]", update.title)
        run(update.command())
        log.info("Updated [bold green]%s[/bold green]", existing.url)
        return

    log.info("Writing a new %s request into [bold]%s[/bold] with %s", forge, target, skill)
    proposal = ask("wt-mr-create", "wt-mr", Proposal, **context)
    create = validate(Create, forge=forge, branch=branch, target=target, **proposal.model_dump())
    if create.branch == create.target:
        raise click.ClickException(f"source and target are both {create.branch}")
    log.info("Title: [bold]%s[/bold]", create.title)
    log.info("Squash on merge: %s", create.squash)
    url = run(create.command()).strip().splitlines()
    log.info("Opened [bold green]%s[/bold green]", url[-1] if url else create.title)


if __name__ == "__main__":
    main()
