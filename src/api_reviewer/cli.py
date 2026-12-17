"""Command line. Use it by hand or as a CI gate: it exits 1 when the score is under --fail-under.

Exit codes: 0 pass, 1 score below the bar, 2 the spec could not be read.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any

import yaml

from .graph import build_graph

MAX_BYTES = 5_000_000
LEVEL = {"high": "error", "medium": "warning", "low": "notice"}


def load_spec(path: Path) -> Any:
    if path.stat().st_size > MAX_BYTES:
        raise ValueError(f"file is larger than {MAX_BYTES} bytes")
    text = path.read_text(encoding="utf-8")
    try:
        return yaml.safe_load(text) if path.suffix.lower() in (".yaml", ".yml") else json.loads(text)
    except (yaml.YAMLError, json.JSONDecodeError) as exc:
        raise ValueError(f"could not parse {path.name}: {exc}") from exc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="api-reviewer", description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    ap.add_argument("file", help="OpenAPI spec, .json or .yaml")
    ap.add_argument("--format", choices=["md", "json", "github"], default="md",
                    help="github prints workflow annotations that show up on a pull request")
    ap.add_argument("--fail-under", type=int, default=0, metavar="SCORE", help="exit 1 if the score is below this")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(levelname)s %(message)s")
    try:
        spec = load_spec(Path(args.file))
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    out = build_graph().invoke({"spec": spec})
    if args.format == "json":
        print(json.dumps({"score": out["score"], "findings": [f.model_dump() for f in out["ordered"]]}, indent=2))
    elif args.format == "github":
        for f in out["ordered"]:
            print(f"::{LEVEL[f.severity]} file={args.file},title={f.check}::{f.where}: {f.message}")
        print(f"API review score: {out['score']}/100")
    else:
        print(out["report"])
    return 1 if out["score"] < args.fail_under else 0
