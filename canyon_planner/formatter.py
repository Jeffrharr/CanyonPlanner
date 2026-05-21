from __future__ import annotations

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from .models import CanyonRecommendation, PlannerResponse

console = Console()

_RISK_COLOR = {
    "low": "green",
    "moderate": "yellow",
    "high": "red",
    "unknown": "dim",
}
_AGE_COLOR = lambda days: "green" if days <= 14 else ("yellow" if days <= 30 else "red")


def print_results(response: PlannerResponse) -> None:
    console.print()
    ts = response.generated_at.strftime("%Y-%m-%d %H:%M UTC")
    console.print(
        Panel.fit(
            f"[bold cyan]Canyon Conditions Planner[/bold cyan]  [dim]· {ts}[/dim]",
        )
    )
    console.print()

    recommended = [r for r in response.recommendations if r.recommended]
    not_recommended = [r for r in response.recommendations if not r.recommended]

    if recommended:
        console.print(f"[bold green]✓ Recommended — {len(recommended)} canyon{'s' if len(recommended) != 1 else ''}[/bold green]\n")
        for rec in recommended:
            _print_card(rec)
    else:
        console.print("[yellow]No canyons meet all criteria for this trip.[/yellow]\n")

    if not_recommended:
        console.print("[dim]Not recommended this trip:[/dim]")
        _print_skip_table(not_recommended)

    if response.flash_flood_outlook_url:
        console.print(f"\n[dim]Flash flood outlook: {response.flash_flood_outlook_url}[/dim]")


def _print_card(rec: CanyonRecommendation) -> None:
    risk_color = _RISK_COLOR.get(rec.flash_flood_risk, "dim")

    danger_badge = ""
    if rec.danger_rating:
        danger_badge = f"  [bold red]{rec.danger_rating}-RATED[/bold red]"

    drops_line = (
        f"{rec.num_drops} rappel{'s' if rec.num_drops != 1 else ''}, max {rec.max_rappel_ft} ft"
        if rec.num_drops > 0
        else "no rappels"
    )

    lines = [
        f"[bold]{rec.canyon}[/bold]  [dim]{rec.region}[/dim]{danger_badge}",
        f"  [dim]{rec.description}[/dim]",
        f"",
        f"  Rating [bold]{rec.technical_rating}[/bold]  ·  {drops_line}  ·  "
        f"Drive [bold]{rec.drive_time_hours}hr[/bold]  ·  Duration [bold]{rec.duration_hours}hr[/bold]",
        f"",
        f"  Flash flood  [{risk_color}]{rec.flash_flood_risk.upper()}[/{risk_color}]  —  {rec.flash_flood_notes}",
        f"  Conditions   {rec.conditions_summary}",
    ]

    if rec.conditions_age_days is not None:
        age_color = _AGE_COLOR(rec.conditions_age_days)
        lines.append(
            f"  Source       [dim]{rec.conditions_source}[/dim]  "
            f"([{age_color}]{rec.conditions_age_days}d ago[/{age_color}])"
        )
    else:
        lines.append(f"  Source       [dim]{rec.conditions_source}[/dim]")

    if rec.permit_required:
        lines.append(f"  Permit       [yellow]required — check recreation.gov[/yellow]")

    if rec.caveats:
        lines.append("")
        for caveat in rec.caveats:
            lines.append(f"  [yellow]⚠ {caveat}[/yellow]")

    border = "red" if rec.danger_rating else "green"
    console.print(Panel("\n".join(lines), border_style=border, padding=(0, 1)))
    console.print()


def _print_skip_table(recs: list[CanyonRecommendation]) -> None:
    table = Table(box=box.SIMPLE, show_header=True, header_style="dim")
    table.add_column("Canyon", style="dim")
    table.add_column("Risk", style="dim")
    table.add_column("Reason", style="dim")

    for rec in recs:
        risk_color = _RISK_COLOR.get(rec.flash_flood_risk, "dim")
        reason = "; ".join(rec.caveats) if rec.caveats else "conditions uncertain"
        table.add_row(
            rec.canyon,
            f"[{risk_color}]{rec.flash_flood_risk}[/{risk_color}]",
            reason,
        )

    console.print(table)
