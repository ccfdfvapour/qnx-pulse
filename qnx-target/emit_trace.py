#!/usr/bin/env python3
"""No-compiler fallback; generates the same virtual-time scenario as the C app."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "analyzer"))
from qnx_pulse.demo import render_csv, scenario  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=["inversion", "fixed"], default="inversion")
    parser.add_argument("--format", choices=["json", "csv"], default="json")
    parser.add_argument("--cycles", type=int, default=4)
    parser.add_argument("--output", "-o", type=Path)
    args = parser.parse_args()
    try:
        data = scenario(args.scenario == "fixed", args.cycles)
    except ValueError as exc:
        parser.error(str(exc))
    text = render_csv(data) if args.format == "csv" else json.dumps(data, indent=2) + "\n"
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
