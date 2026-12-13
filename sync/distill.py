"""Helpers for exporting pending transcripts and applying distilled enrichments."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from db import DATA_DIR, slugify, upsert_item, utc_now_iso
from sync.youtube_sync import RAW_VIDEOS_DIR

PENDING_PATH = DATA_DIR / "pending_enrichment.json"


def _compact_transcript(text: str, max_chars: int = 18000) -> str:
    text = (text or "").strip()
    if len(text) <= max_chars:
        return text
    head = int(max_chars * 0.65)
    tail = max_chars - head - 30
    return f"{text[:head]}\n...[transcript trimmed]...\n{text[-tail:]}"


def export_pending_enrichment(conn, output_path: Path | None = None) -> dict[str, Any]:
    out = output_path or PENDING_PATH
    out.parent.mkdir(parents=True, exist_ok=True)
    rows = conn.execute(
        """
        SELECT video_id, title, published_at, duration_sec, video_type,
               chapters_json, extracted_links_json, has_transcript
        FROM videos
        WHERE transcript_enriched = 0
        ORDER BY published_at DESC, processed_at DESC
        """
    ).fetchall()

    pending_videos: list[dict[str, Any]] = []
    for r in rows:
        vid = r["video_id"]
        raw_file = RAW_VIDEOS_DIR / f"{vid}.json"
        transcript = ""
        description = ""
        if raw_file.exists():
            try:
                raw = json.loads(raw_file.read_text(encoding="utf-8"))
                transcript = raw.get("transcript") or ""
                description = raw.get("description") or ""
            except Exception:
                pass
        pending_videos.append(
            {
                "video_id": vid,
                "url": f"https://www.youtube.com/watch?v={vid}",
                "title": r["title"],
                "published_at": r["published_at"],
                "duration_sec": r["duration_sec"],
                "video_type": r["video_type"],
                "chapters": json.loads(r["chapters_json"] or "[]"),
                "extracted_links": json.loads(r["extracted_links_json"] or "[]"),
                "description_excerpt": description[:1800],
                "has_transcript": bool(r["has_transcript"]),
                "transcript": _compact_transcript(transcript),
            }
        )

    payload = {
        "generated_at": utc_now_iso(),
        "pending_count": len(pending_videos),
        "videos": pending_videos,
    }
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"pending_count": len(pending_videos), "path": str(out)}


def apply_enrichment_file(conn, enrichment_path: Path) -> dict[str, Any]:
    raw = json.loads(enrichment_path.read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        items = raw.get("items") or []
        enriched_video_ids = list(raw.get("enriched_video_ids") or [])
    elif isinstance(raw, list):
        items = raw
        enriched_video_ids = []
    else:
        raise ValueError("Enrichment JSON must be a list of items or a dict with 'items'.")

    started = utc_now_iso()
    added = 0
    updated = 0
    diffs: list[dict[str, Any]] = []
    seen_video_ids: set[str] = set(enriched_video_ids)

    for item in items:
        if not isinstance(item, dict) or not (item.get("name") or item.get("id")):
            continue
        item.setdefault("id", slugify(item.get("name", "")))
        item.setdefault("source_flags", "youtube")
        for sv in item.get("source_videos") or []:
            if isinstance(sv, dict) and sv.get("video_id"):
                seen_video_ids.add(sv["video_id"])
        action, item_diffs = upsert_item(conn, item, force_verdict=bool(item.get("verdict")))
        if action == "added":
            added += 1
        elif action == "updated":
            updated += 1
        diffs.extend(item_diffs)

    marked_videos = 0
    for vid in seen_video_ids:
        cur = conn.execute("UPDATE videos SET transcript_enriched = 1 WHERE video_id = ?", (vid,))
        marked_videos += cur.rowcount

    completed = utc_now_iso()
    conn.execute(
        """
        INSERT INTO sync_runs (started_at, completed_at, mode, videos_processed, items_added, items_updated, diff_json)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (started, completed, "enrichment", marked_videos, added, updated, json.dumps(diffs)),
    )
    conn.commit()
    pending_info = export_pending_enrichment(conn)
    return {
        "items_added": added,
        "items_updated": updated,
        "videos_marked_enriched": marked_videos,
        "diffs_count": len(diffs),
        "remaining_pending": pending_info["pending_count"],
    }
