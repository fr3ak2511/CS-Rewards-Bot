#!/usr/bin/env python3
"""Owner-only CLI helper for an audited Progression manual-attention release.

This tool edits only bot_meta.json in the checked-out runtime-state worktree.
It does not open a browser, inspect the portal, or initiate reward claims.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import sys

from progression_inspection_queue import release_progression_manual_attention_hold


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--meta", required=True, type=Path)
    parser.add_argument("--players", required=True, type=Path)
    parser.add_argument("--player-id", required=True)
    parser.add_argument("--actor", default=os.getenv("GITHUB_ACTOR", ""))
    parser.add_argument("--reason", required=True)
    args = parser.parse_args(argv)

    player_id = args.player_id.strip()
    try:
        with args.players.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if "player_id" not in (reader.fieldnames or []):
                raise ValueError("players.csv is missing the player_id column")
            configured_ids = [
                str(row.get("player_id") or "").strip()
                for row in reader
                if str(row.get("player_id") or "").strip()
            ]
        if not configured_ids or len(configured_ids) != len(set(configured_ids)):
            raise ValueError("configured roster is empty or contains duplicate Player IDs")
        if player_id not in set(configured_ids):
            raise ValueError("the exact Player ID is not in the configured production roster")

        with args.meta.open("r", encoding="utf-8") as handle:
            meta = json.load(handle)
        if not isinstance(meta, dict):
            raise ValueError("bot_meta.json must contain a JSON object")

        audit = release_progression_manual_attention_hold(
            meta,
            player_id,
            actor=args.actor,
            reason=args.reason,
            now=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
        temporary_path = args.meta.with_name(args.meta.name + ".tmp")
        temporary_path.write_text(
            json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary_path, args.meta)
        print(
            "AUDITED_PROGRESSION_HOLD_RELEASE=SUCCESS "
            f"account_suffix=…{audit['player_id_last4']} "
            f"actor={audit['released_by']} at={audit['released_at']}"
        )
        return 0
    except Exception as exc:
        print(
            f"AUDITED_PROGRESSION_HOLD_RELEASE=REJECTED "
            f"reason={type(exc).__name__}: {str(exc)[:240]}",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
