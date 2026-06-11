from __future__ import annotations

import logging
import sys

import click
from dotenv import load_dotenv
from rich.console import Console

from .formatter import print_results
from .orchestrator import parse_constraints_from_prompt, run_planner

load_dotenv()
console = Console()


@click.command()
@click.argument("prompt", required=False)
@click.option("--verbose", "-v", is_flag=True, help="Show agent progress and tool calls")
@click.option(
    "--max-results", "-n",
    default=None,
    type=int,
    help="Stop after finding this many recommended canyons (default: 3, or as stated in prompt)",
)
def main(prompt: str | None, verbose: bool, max_results: int | None) -> None:
    """
    Utah Canyon Conditions Planner

    Describe your trip in plain English and get ranked canyon recommendations
    with real-time conditions, flash flood risk, and drive times.

    \b
    Examples:
      canyon-planner "Weekend trip from Denver, intermediate, 6 hours, pothole canyons"
      canyon-planner "Leaving from Salt Lake City May 24-25, beginner group of 3, half day"
      canyon-planner -v "Expert canyoneers from Las Vegas, looking for a big day out"
    """
    # Show cache/orchestrator INFO logs in verbose mode; suppress them otherwise
    # so normal CLI runs aren't cluttered with internal diagnostics.
    logging.basicConfig(
        level=logging.INFO if verbose else logging.WARNING,
        format="%(name)s: %(message)s",
    )

    if not prompt:
        prompt = click.prompt("Describe your trip")

    try:
        console.print()
        constraints = parse_constraints_from_prompt(prompt, verbose=verbose)

        # CLI flag wins over NLP-extracted value
        if max_results is not None:
            constraints = constraints.model_copy(update={"max_results": max_results})

        if verbose:
            console.print(
                f"[dim]Parsed: {constraints.origin} · "
                f"{constraints.date_range[0]}–{constraints.date_range[1]} · "
                f"{constraints.max_duration_hours}hr · "
                f"{constraints.experience} · "
                f"group {constraints.group_size} · "
                f"{'pothole ' if constraints.pothole_preference else ''}preference · "
                f"max_results {constraints.max_results}[/dim]"
            )

        response = run_planner(constraints, verbose=verbose, prompt=prompt)
        print_results(response)

    except KeyboardInterrupt:
        console.print("\n[yellow]Cancelled.[/yellow]")
        sys.exit(1)
    except Exception as e:
        console.print(f"\n[red]Error:[/red] {e}")
        if verbose:
            import traceback
            traceback.print_exc()
        sys.exit(1)
