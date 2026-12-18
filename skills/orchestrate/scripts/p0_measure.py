#!/usr/bin/env python3
"""Opt-in P0 collection and JSON reporting. No network or orchestration calls."""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys

from p0_report import report
from p0_sources import Collector
from p0_store import Budget, Ledger, MeasurementError


def positive(value):
    result = int(value)
    if not 0 < result < 2**63 - 1:
        raise argparse.ArgumentTypeError("must be a positive supported integer")
    return result


def arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    collect = sub.add_parser("collect", help="incrementally ingest explicit, local sources")
    collect.add_argument("--db", type=Path, required=True, help="database in an owner-only directory")
    collect.add_argument("--project", type=Path, action="append", required=True,
                         help="exact checkout path; repeat to opt in additional checkouts")
    for option in ("claude-projects", "codex-state", "orca-db", "agy-db", "gemini-projects", "manifest"):
        collect.add_argument("--" + option, type=Path, action="append", default=[])
    collect.add_argument("--max-files", type=positive, default=128, help="JSONL files advanced per invocation")
    collect.add_argument("--max-bytes", type=positive, default=128 * 1024 * 1024, help="JSONL byte budget")
    collect.add_argument("--max-rows", type=positive, default=1000, help="maximum scoped index rows per source query")
    collect.add_argument("--replay", action="store_true", help="re-read selected JSONL files; stable IDs remain deduplicated")
    show = sub.add_parser("report", help="read the existing aggregate without collecting")
    show.add_argument("--db", type=Path, required=True)
    return parser.parse_args(argv)


def main(argv=None):
    args = arguments(argv)
    # This process creates only the requested local ledger and SQLite sidecars.
    os.umask(0o077)
    try:
        if args.command == "report":
            with Ledger(args.db) as ledger:
                ledger.db.execute("BEGIN")  # one consistent read snapshot
                print(json.dumps(report(ledger), indent=2, allow_nan=False))
            return 0
        projects = sorted({path.expanduser().resolve(strict=True) for path in args.project})
        if not all(path.is_dir() for path in projects):
            raise MeasurementError("each project must be an existing checkout directory")
        database = args.db.expanduser().resolve()
        if any(database.is_relative_to(path) for path in (*projects, Path(__file__).resolve().parents[3])):
            raise MeasurementError("keep the ledger outside checkouts")
        adapters = (("claude", args.claude_projects), ("codex", args.codex_state), ("orca", args.orca_db),
                    ("agy", args.agy_db), ("gemini", args.gemini_projects), ("manifest", args.manifest))
        if not any(paths for _, paths in adapters):
            raise MeasurementError("select at least one explicit source")
        budget = Budget(args.max_files, args.max_bytes)
        with Ledger(args.db, projects) as ledger:
            collector = Collector(ledger, projects, budget, args.max_rows, args.replay)
            for family, paths in adapters:
                for path in sorted({p.expanduser().resolve() for p in paths}):
                    collector.run(family, path, getattr(collector, family))
            ledger.db.execute("BEGIN")
            output = report(ledger)
            output["collection"] = {"advanced_files": budget.read_files, "bytes_read": budget.read_bytes,
                                    "budget_exhausted": budget.exhausted}
            print(json.dumps(output, indent=2, allow_nan=False))
        return 0
    except MeasurementError as exc:
        print(f"measurement: {exc}", file=sys.stderr)
    except (OSError, sqlite3.Error, ValueError, RecursionError):
        # No raw exception text: source paths and values may be private.
        print("measurement: local ledger or source unavailable", file=sys.stderr)
    except Exception:
        print("measurement: unexpected collector or report error", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
