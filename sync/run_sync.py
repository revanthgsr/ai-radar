"""CLI entry point for AI Radar syncing and transcript enrichment application."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from db import get_connection, init_db, utc_now_iso
from sync.ai_search_io import sync_all_ai_search_io
from sync.distill import apply_enrichment_file, export_pending_enrichment
from sync.youtube_sync import sync_youtube_videos


def run_sync(mode: str, max_detail_fetches: int = 35) -> dict:
    init_db()
    conn = get_connection()
    started = utc_now_iso()
    try:
        ais_res = sync_all_ai_search_io(conn, max_detail_fetches=max_detail_fetches)
        yt_res = {"candidates": 0, "new_videos_processed": 0, "transcripts_fetched": 0}
        if mode in ("backfill", "weekly"):
            yt_res = sync_youtube_videos(conn, mode=mode)

        pending = export_pending_enrichment(conn)
        completed = utc_now_iso()
        conn.execute(
            """
            INSERT INTO sync_runs (started_at, completed_at, mode, videos_processed, items_added, items_updated, diff_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                started,
                completed,
                mode,
                yt_res["new_videos_processed"],
                ais_res["added"],
                ais_res["updated"],
                json.dumps(ais_res["diffs"]),
            ),
        )
        conn.commit()
        return {
            "mode": mode,
            "ai_search_io": {
                "added": ais_res["added"],
                "updated": ais_res["updated"],
                "diffs": len(ais_res["diffs"]),
            },
            "youtube": yt_res,
            "pending_enrichment": pending,
        }
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="AI Radar Sync CLI")
    parser.add_argument(
        "--mode",
        choices=["backfill", "weekly", "ai-search-only"],
        default="weekly",
        help="Sync mode to execute",
    )
    parser.add_argument(
        "--apply-enrichment",
        type=str,
        default="",
        help="Path to JSON file containing distilled items to upsert",
    )
    parser.add_argument(
        "--max-detail-fetches",
        type=int,
        default=35,
        help="Max /tool/<slug> detail fetches from ai-search.io",
    )
    args = parser.parse_args()

    init_db()
    if args.apply_enrichment:
        conn = get_connection()
        try:
            res = apply_enrichment_file(conn, Path(args.apply_enrichment))
            print(json.dumps(res, indent=2))
        finally:
            conn.close()
        return

    res = run_sync(args.mode, max_detail_fetches=args.max_detail_fetches)
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
