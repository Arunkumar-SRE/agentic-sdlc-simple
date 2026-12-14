"""
Command line.

  python -m agentic_sdlc run -r "Build a scalable URL shortener service with APIs, persistence, and analytics."
  python -m agentic_sdlc run -r "Enhance the existing URL shortener: add a max_clicks limit per link; ..."
  python -m agentic_sdlc demo          # runs all five example scenarios into examples/

Without --auto-approve you are asked to approve the plan and the release in the terminal.
Exit code: 0 completed, 2 stopped for a human or failed.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .llm import get_llm
from .orchestrator import Approver, Orchestrator

ROOT = Path(__file__).resolve().parent.parent
SERVICE = ROOT / "url_shortener"   # the existing codebase for brownfield runs

MANDATORY = "Build a scalable URL shortener service with APIs, persistence, and analytics."
SCENARIOS = [  # name, requirement, plant a bug?, expected outcome
    ("1-greenfield", MANDATORY, False, "completed"),
    ("2-brownfield", "Enhance the existing URL shortener: add a max_clicks limit per link; once reached, "
                     "redirects return 410 and analytics report remaining clicks.", False, "completed"),
    ("3-ambiguous", "Make links better and track stuff.", False, "needs_human"),
    ("4-recovery", MANDATORY, True, "completed"),
    ("5-out-of-domain", "Build a todo list REST API with users and due dates.", False, "needs_human"),
]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agentic_sdlc", description="Requirement in, reviewed engineering output out.")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run one requirement")
    run.add_argument("-r", "--requirement", required=True, help="the requirement, in plain words")
    run.add_argument("--out", type=Path, default=ROOT / "runs" / "latest", help="output folder (default runs/latest)")
    run.add_argument("--repo", type=Path, help="existing codebase for a change (default: url_shortener/)")
    run.add_argument("--inject-fault", action="store_true", help="plant a bug in the first code attempt (demo)")
    add_common(run)

    demo = sub.add_parser("demo", help="run all five example scenarios into examples/")
    add_common(demo)

    args = parser.parse_args(argv)
    approver = Approver("auto" if args.auto_approve else "reject" if args.reject else "interactive")
    orchestrator = Orchestrator(llm=get_llm(args.llm), approver=approver, max_repairs=args.max_repairs)

    if args.command == "run":
        ctx = orchestrator.run(args.requirement, args.out, repo_dir=args.repo or SERVICE, inject_fault=args.inject_fault)
        return 0 if ctx.read("outcome") == "completed" else 2

    results = {}
    for name, text, fault, expected in SCENARIOS:
        print(f"\n################ {name} ################")
        ctx = orchestrator.run(text, ROOT / "examples" / name, repo_dir=SERVICE, inject_fault=fault)
        results[name] = (ctx.read("outcome"), expected)
    print("\nScenario            outcome       expected")
    for name, (got, expected) in results.items():
        print(f"{name:20}{got:14}{expected}  {'OK' if got == expected else 'UNEXPECTED'}")
    return 0 if all(got == expected for got, expected in results.values()) else 1


def add_common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--llm", choices=["offline", "claude"], default="offline", help="offline (default) or claude")
    gate = p.add_mutually_exclusive_group()
    gate.add_argument("--auto-approve", action="store_true", help="approve every human gate (demo and CI)")
    gate.add_argument("--reject", action="store_true", help="reject every human gate")
    p.add_argument("--max-repairs", type=int, default=2, help="repair rounds allowed after validation fails")


if __name__ == "__main__":
    sys.exit(main())
