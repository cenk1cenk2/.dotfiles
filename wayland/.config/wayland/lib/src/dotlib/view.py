"""The look the interactive scripts share: yellow rules over aligned rows, bars,
and a filled dot on whatever is current."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from rich.console import Console, RenderableType
from rich.markup import escape
from rich.progress_bar import ProgressBar
from rich.table import Table

type Row = tuple[RenderableType, ...]


def section(console: Console, title: str, *groups: Sequence[Row]) -> None:
    """Rows under one rule; each group aligns its own columns, and a section
    without any row prints nothing."""
    if not any(groups):
        return
    console.rule(f"[bold yellow]{escape(title)}[/]")
    for group in groups:
        rows(console, group)


def rows(console: Console, group: Sequence[Row]) -> None:
    """Rows of a bold label and its values, in aligned columns."""
    if not group:
        return
    grid = Table.grid(padding=(0, 2))
    grid.add_column(style="bold", min_width=14)
    for row in group:
        grid.add_row(*row)
    console.print(grid)


def applied(console: Console, what: str) -> None:
    console.print(f"[bold green]● Applied[/] [yellow]{escape(what)}[/]")


def bar(share: float, style: str) -> ProgressBar:
    return ProgressBar(
        total=1,
        completed=min(max(share, 0), 1),
        width=24,
        complete_style=style,
        finished_style=style,
    )


def mark(text: str, on: bool) -> str:
    """`text` behind a green dot, or dimmed behind an empty one."""
    return f"[bold green]● {escape(text)}[/]" if on else f"[dim]○ {escape(text)}[/]"


def choices(names: Iterable[str], current: str | None) -> str:
    return "  ".join(mark(name, name == current) for name in names)
