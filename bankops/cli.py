"""Command-line interface: `bankops <command>`."""

from __future__ import annotations

import json
import sys

import click

from . import __version__
from .checks import run_all
from .db import connect, init_schema, reset_data
from .incidents import rca_template, sync_incident
from .seed import FAULTS, seed as seed_data

ICON = {True: "OK  ", False: "FAIL"}


@click.group()
@click.version_option(__version__)
def main() -> None:
    """Production-support health checks for an RTGS/NEFT payments database."""


@main.command("init-db")
def init_db() -> None:
    """Create tables and indexes."""
    with connect() as conn:
        init_schema(conn)
    click.echo("Schema ready.")


@main.command()
@click.option("--accounts", default=50, show_default=True)
@click.option("--batches", default=20, show_default=True)
@click.option("--faults", default="", help=f"Comma list of {', '.join(FAULTS)}, or 'all'.")
def seed(accounts: int, batches: int, faults: str) -> None:
    """Load synthetic data (wipes existing data)."""
    chosen = FAULTS if faults == "all" else tuple(f for f in faults.split(",") if f)
    with connect() as conn:
        init_schema(conn)
        reset_data(conn)
        out = seed_data(conn, accounts=accounts, batches=batches, faults=chosen)
    click.echo(f"Seeded {out['accounts']} accounts, {out['transfers']} transfers. "
               f"Faults: {', '.join(out['faults']) or 'none'}.")


@main.command()
@click.option("--json", "as_json", is_flag=True, help="Machine-readable output.")
@click.option("--no-incidents", is_flag=True, help="Report only; don't open or resolve incidents.")
def check(as_json: bool, no_incidents: bool) -> None:
    """Run every health check once. Exit code 2 if any check fails."""
    with connect() as conn:
        results = run_all(conn)
        actions = {r.name: ("none" if no_incidents else sync_incident(conn, r)) for r in results}

    if as_json:
        click.echo(json.dumps([{**r.__dict__, "priority": r.priority, "incident": actions[r.name]}
                               for r in results], default=str, indent=2))
    else:
        for r in results:
            tag = "SKIP" if r.skipped else ICON[r.ok]
            prio = f" [{r.priority}]" if r.priority else ""
            inc = f" -> incident {actions[r.name]}" if actions[r.name] != "none" else ""
            click.echo(f"{tag} {r.name:<22}{prio} {r.summary}{inc}")
    sys.exit(2 if any(not r.ok and not r.skipped for r in results) else 0)


@main.command()
def incidents() -> None:
    """List open incidents, highest priority first."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT incident_id, priority, check_name, opened_at, summary FROM ops_incidents "
            "WHERE status = 'OPEN' ORDER BY priority, opened_at"
        ).fetchall()
    if not rows:
        click.echo("No open incidents.")
    for iid, prio, name, opened, summary in rows:
        click.echo(f"INC{iid:06d} {prio} {opened:%H:%M} {name}: {summary}")


@main.command()
@click.argument("incident_id", type=int)
def rca(incident_id: int) -> None:
    """Print a root-cause-analysis draft for an incident."""
    with connect() as conn:
        click.echo(rca_template(conn, incident_id))


@main.command()
@click.option("--port", default=9108, show_default=True)
@click.option("--interval", default=60, show_default=True, help="Seconds between check runs.")
def serve(port: int, interval: int) -> None:
    """Run checks on a timer and expose Prometheus metrics."""
    from .metrics import serve as serve_metrics
    serve_metrics(port, interval)


if __name__ == "__main__":
    main()
