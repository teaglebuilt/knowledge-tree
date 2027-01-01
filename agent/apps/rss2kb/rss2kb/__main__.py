"""rss2kb CLI: `python -m rss2kb promote|digest [--dry-run]`. Prints a JSON report."""

from __future__ import annotations

import argparse
import dataclasses
import json
import logging
import sys

from . import config, digest, promote
from .freshrss import FreshRSS


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rss2kb")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("promote", help="store promoted FreshRSS articles in the knowledge base")
    p.add_argument("--limit", type=int, help=f"articles per run (default {config.MAX_ITEMS})")
    d = sub.add_parser("digest", help="store a digest of what was stored recently")
    d.add_argument("--days", type=int, help=f"window in days (default {config.DIGEST_DAYS})")
    for s in (p, d):
        s.add_argument("--dry-run", action="store_true", help="write nothing, print the plan")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s",
                        stream=sys.stderr)

    if not (config.FRESHRSS_USER and config.FRESHRSS_API_PASSWORD):
        parser.error("FRESHRSS_USER and FRESHRSS_API_PASSWORD are required")
    reader = FreshRSS(config.FRESHRSS_URL, config.FRESHRSS_USER, config.FRESHRSS_API_PASSWORD)

    if args.command == "digest":
        print(json.dumps(digest.run(reader, args.days, args.dry_run), indent=2))
        return 0
    report = promote.run(reader, dry_run=args.dry_run, limit=args.limit)
    print(json.dumps({"counts": report.counts(),
                      "results": [dataclasses.asdict(r) for r in report.results]}, indent=2))
    # Permanent failures are labelled and reported; only a run that could not
    # store anything it tried is a failed Job.
    tried = [r for r in report.results if r.status != "planned"]
    return 1 if tried and all(r.status == "retry" for r in tried) else 0


if __name__ == "__main__":
    sys.exit(main())
