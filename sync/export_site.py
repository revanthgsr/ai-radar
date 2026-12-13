"""Export SQLite database to docs/data.json for GitHub Pages hosting."""

from __future__ import annotations

import json
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from db import (
    ACTIVE_DOMAINS,
    ARCHIVED_DOMAINS,
    DOMAIN_LABELS,
    VALID_STATUS,
    get_connection,
    init_db,
    query_items,
    utc_now_iso,
)

DOCS_DIR = BASE_DIR / "docs"


def export_static_site() -> dict:
    init_db()
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    conn = get_connection()
    try:
        items = query_items(conn, domain="all", include_archived=True, sort="updated")

        domain_counts = {d: 0 for d in ACTIVE_DOMAINS + ARCHIVED_DOMAINS}
        for r in conn.execute("SELECT domain, COUNT(*) AS cnt FROM items GROUP BY domain").fetchall():
            domain_counts[r["domain"]] = r["cnt"]

        status_counts = {s: 0 for s in VALID_STATUS}
        for r in conn.execute("SELECT user_status, COUNT(*) AS cnt FROM items GROUP BY user_status").fetchall():
            status_counts[r["user_status"]] = r["cnt"]

        active_total = sum(domain_counts[d] for d in ACTIVE_DOMAINS)
        open_source_active = conn.execute(
            f"SELECT COUNT(*) AS cnt FROM items WHERE is_open_source = 1 AND domain IN ({','.join('?' for _ in ACTIVE_DOMAINS)})",
            ACTIVE_DOMAINS,
        ).fetchone()["cnt"]
        verdict_active = conn.execute(
            f"SELECT COUNT(*) AS cnt FROM items WHERE verdict != '' AND domain IN ({','.join('?' for _ in ACTIVE_DOMAINS)})",
            ACTIVE_DOMAINS,
        ).fetchone()["cnt"]
        videos_total = conn.execute("SELECT COUNT(*) AS cnt FROM videos").fetchone()["cnt"]
        pending_videos = conn.execute("SELECT COUNT(*) AS cnt FROM videos WHERE transcript_enriched = 0").fetchone()["cnt"]
        last_run = conn.execute("SELECT * FROM sync_runs ORDER BY id DESC LIMIT 1").fetchone()

        runs_rows = conn.execute("SELECT * FROM sync_runs ORDER BY id DESC LIMIT 15").fetchall()
        runs = []
        for r in runs_rows:
            d = dict(r)
            try:
                d["diffs"] = json.loads(d.pop("diff_json") or "[]")
            except Exception:
                d["diffs"] = []
            runs.append(d)

        data_payload = {
            "exported_at": utc_now_iso(),
            "stats": {
                "active_total": active_total,
                "open_source_active": open_source_active,
                "verdict_active": verdict_active,
                "domain_counts": domain_counts,
                "domain_labels": DOMAIN_LABELS,
                "active_domains": ACTIVE_DOMAINS,
                "archived_domains": ARCHIVED_DOMAINS,
                "status_counts": status_counts,
                "videos_total": videos_total,
                "pending_transcripts": pending_videos,
                "last_sync": dict(last_run) if last_run else None,
            },
            "items": items,
            "runs": runs,
        }

        (DOCS_DIR / "data.json").write_text(
            json.dumps(data_payload, ensure_ascii=False), encoding="utf-8"
        )
        (DOCS_DIR / ".nojekyll").write_text("", encoding="utf-8")

        return {"items": len(items), "runs": len(runs), "docs_dir": str(DOCS_DIR)}
    finally:
        conn.close()


if __name__ == "__main__":
    res = export_static_site()
    print(json.dumps(res, indent=2))
