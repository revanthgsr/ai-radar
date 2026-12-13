"""SQLite database layer for AI Radar."""

from __future__ import annotations

import json
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "ai_radar.db"
EXPORTS_DIR = BASE_DIR / "exports"

ACTIVE_DOMAINS = [
    "llm",
    "harnesses",
    "workflows",
    "image",
    "video",
    "world_models",
    "robotics",
    "bio",
    "cyber",
    "knowledge",
    "research",
]
ARCHIVED_DOMAINS = ["speech", "3d"]
ALL_DOMAINS = ACTIVE_DOMAINS + ARCHIVED_DOMAINS

DOMAIN_LABELS = {
    "llm": "Open-Source & Frontier LLMs",
    "harnesses": "Agent Harnesses & Coding",
    "workflows": "Workflow & Automation",
    "image": "Image & ComfyUI",
    "video": "Video & Creative",
    "world_models": "World Models & Sim",
    "robotics": "Robotics & Physical AI",
    "bio": "Bio, DNA & Wetware",
    "cyber": "Cybersecurity & Rev-Eng",
    "knowledge": "Knowledge & Productivity",
    "research": "Key Research",
    "speech": "Speech & Audio",
    "3d": "3D Modeling",
}

VALID_COMMERCIAL = {"Yes", "No", "Check License", "Paid/API"}
VALID_VRAM = {"CPU-only", "<= 4GB", "<= 8GB", "12-16GB", "24GB+", "Cloud-only", "Unknown"}
VALID_STATUS = {"inbox", "explore_next", "trying", "using", "skipped"}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def slugify(text: str) -> str:
    s = (text or "").strip().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s)
    s = re.sub(r"-+", "-", s).strip("-")
    return s or "item"


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_db(db_path: Path | None = None) -> None:
    conn = get_connection(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS items (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                creator TEXT DEFAULT '',
                domain TEXT NOT NULL,
                sub_category TEXT DEFAULT '',
                is_open_source INTEGER DEFAULT 0,
                license TEXT DEFAULT '',
                commercial_ok TEXT DEFAULT 'Check License',
                run_tiers TEXT DEFAULT '[]',
                vram_tier TEXT DEFAULT 'Unknown',
                where_to_run_notes TEXT DEFAULT '',
                leaderboard_category TEXT DEFAULT '',
                leaderboard_score REAL,
                leaderboard_rank INTEGER,
                summary TEXT DEFAULT '',
                verdict TEXT DEFAULT '',
                pros TEXT DEFAULT '[]',
                cons TEXT DEFAULT '[]',
                official_url TEXT DEFAULT '',
                github_url TEXT DEFAULT '',
                huggingface_url TEXT DEFAULT '',
                comfyui_workflow_url TEXT DEFAULT '',
                gguf_url TEXT DEFAULT '',
                paper_url TEXT DEFAULT '',
                ai_search_io_url TEXT DEFAULT '',
                extra_links TEXT DEFAULT '[]',
                source_videos TEXT DEFAULT '[]',
                release_date TEXT DEFAULT '',
                first_seen_at TEXT NOT NULL,
                last_updated_at TEXT NOT NULL,
                source_flags TEXT DEFAULT '',
                user_status TEXT DEFAULT 'inbox',
                user_notes TEXT DEFAULT '',
                is_pinned INTEGER DEFAULT 0
            );

            CREATE INDEX IF NOT EXISTS idx_items_domain ON items(domain);
            CREATE INDEX IF NOT EXISTS idx_items_status ON items(user_status);
            CREATE INDEX IF NOT EXISTS idx_items_updated ON items(last_updated_at);

            CREATE TABLE IF NOT EXISTS videos (
                video_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                published_at TEXT DEFAULT '',
                duration_sec INTEGER DEFAULT 0,
                video_type TEXT DEFAULT '',
                description TEXT DEFAULT '',
                chapters_json TEXT DEFAULT '[]',
                extracted_links_json TEXT DEFAULT '[]',
                has_transcript INTEGER DEFAULT 0,
                transcript_enriched INTEGER DEFAULT 0,
                processed_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sync_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at TEXT NOT NULL,
                completed_at TEXT DEFAULT '',
                mode TEXT NOT NULL,
                videos_processed INTEGER DEFAULT 0,
                items_added INTEGER DEFAULT 0,
                items_updated INTEGER DEFAULT 0,
                diff_json TEXT DEFAULT '[]'
            );
            """
        )
        conn.commit()
    finally:
        conn.close()


def _parse_json_field(val: Any, default: Any) -> Any:
    if val is None or val == "":
        return default
    if isinstance(val, (list, dict)):
        return val
    try:
        return json.loads(val)
    except (TypeError, ValueError):
        return default


def row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    for field in ("run_tiers", "pros", "cons", "extra_links", "source_videos"):
        d[field] = _parse_json_field(d.get(field), [])
    d["is_open_source"] = bool(d.get("is_open_source"))
    d["is_pinned"] = bool(d.get("is_pinned"))
    d["source_flags_list"] = [s for s in (d.get("source_flags") or "").split(",") if s]
    d["domain_label"] = DOMAIN_LABELS.get(d.get("domain", ""), d.get("domain", ""))
    return d


def _merge_list_unique(existing: list[Any], incoming: list[Any], key_fn=None) -> list[Any]:
    if not incoming:
        return list(existing)
    result = list(existing)
    if key_fn is None:
        seen = {json.dumps(x, sort_keys=True) if isinstance(x, dict) else str(x) for x in result}
        for item in incoming:
            k = json.dumps(item, sort_keys=True) if isinstance(item, dict) else str(item)
            if k and k not in seen:
                seen.add(k)
                result.append(item)
    else:
        seen = {key_fn(x) for x in result if key_fn(x)}
        for item in incoming:
            k = key_fn(item)
            if k and k not in seen:
                seen.add(k)
                result.append(item)
    return result


def _merge_csv_flags(existing: str, incoming: str) -> str:
    parts = [p.strip() for p in (existing or "").split(",") if p.strip()]
    for p in (incoming or "").split(","):
        p = p.strip()
        if p and p not in parts:
            parts.append(p)
    return ",".join(parts)


def _prefer_richer(existing: str, incoming: str, force: bool = False) -> str:
    inc = (incoming or "").strip()
    ext = (existing or "").strip()
    if not inc:
        return ext
    if force or not ext:
        return inc
    if len(inc) > len(ext) + 20:
        return inc
    return ext


def upsert_item(
    conn: sqlite3.Connection,
    item: dict[str, Any],
    *,
    force_verdict: bool = False,
    preserve_user_fields: bool = True,
) -> tuple[str, list[dict[str, Any]]]:
    """Insert or merge an item into SQLite. Returns (action, diffs)."""
    now = utc_now_iso()
    item_id = slugify(item.get("id") or item.get("name") or "")
    name = (item.get("name") or "").strip() or item_id
    domain = (item.get("domain") or "llm").strip().lower()
    if domain not in ALL_DOMAINS:
        domain = "research"

    existing_row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    diffs: list[dict[str, Any]] = []

    if existing_row is None:
        run_tiers = _parse_json_field(item.get("run_tiers"), [])
        pros = _parse_json_field(item.get("pros"), [])
        cons = _parse_json_field(item.get("cons"), [])
        extra_links = _parse_json_field(item.get("extra_links"), [])
        source_videos = _parse_json_field(item.get("source_videos"), [])
        user_status = item.get("user_status") if item.get("user_status") in VALID_STATUS else "inbox"
        commercial_ok = item.get("commercial_ok") if item.get("commercial_ok") in VALID_COMMERCIAL else "Check License"
        vram_tier = item.get("vram_tier") if item.get("vram_tier") in VALID_VRAM else "Unknown"

        conn.execute(
            """
            INSERT INTO items (
                id, name, creator, domain, sub_category,
                is_open_source, license, commercial_ok,
                run_tiers, vram_tier, where_to_run_notes,
                leaderboard_category, leaderboard_score, leaderboard_rank,
                summary, verdict, pros, cons,
                official_url, github_url, huggingface_url,
                comfyui_workflow_url, gguf_url, paper_url, ai_search_io_url,
                extra_links, source_videos,
                release_date, first_seen_at, last_updated_at, source_flags,
                user_status, user_notes, is_pinned
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item_id,
                name,
                (item.get("creator") or "").strip(),
                domain,
                (item.get("sub_category") or "").strip(),
                1 if item.get("is_open_source") else 0,
                (item.get("license") or "").strip(),
                commercial_ok,
                json.dumps(run_tiers),
                vram_tier,
                (item.get("where_to_run_notes") or "").strip(),
                (item.get("leaderboard_category") or "").strip(),
                item.get("leaderboard_score"),
                item.get("leaderboard_rank"),
                (item.get("summary") or "").strip(),
                (item.get("verdict") or "").strip(),
                json.dumps(pros),
                json.dumps(cons),
                (item.get("official_url") or "").strip(),
                (item.get("github_url") or "").strip(),
                (item.get("huggingface_url") or "").strip(),
                (item.get("comfyui_workflow_url") or "").strip(),
                (item.get("gguf_url") or "").strip(),
                (item.get("paper_url") or "").strip(),
                (item.get("ai_search_io_url") or "").strip(),
                json.dumps(extra_links),
                json.dumps(source_videos),
                (item.get("release_date") or "").strip(),
                item.get("first_seen_at") or now,
                item.get("last_updated_at") or now,
                _merge_csv_flags("", item.get("source_flags") or ""),
                user_status,
                (item.get("user_notes") or "").strip(),
                1 if item.get("is_pinned") else 0,
            ),
        )
        diffs.append({"item_id": item_id, "name": name, "domain": domain, "change": "added", "detail": item.get("sub_category") or domain})
        return "added", diffs

    ex = row_to_dict(existing_row)
    changed = False

    # Scalar merges
    new_creator = (item.get("creator") or "").strip() or ex["creator"]
    new_sub = (item.get("sub_category") or "").strip() or ex["sub_category"]

    # Prefer domain from youtube/curated enrichment over generic ai-search.io guess when explicitly provided
    new_domain = ex["domain"]
    if item.get("domain") and item.get("domain") in ALL_DOMAINS:
        if ex["domain"] in ("research", "llm") and item["domain"] in ("robotics", "harnesses", "workflows", "knowledge", "bio", "world_models", "cyber"):
            new_domain = item["domain"]
        elif item.get("force_domain"):
            new_domain = item["domain"]

    new_open = 1 if (ex["is_open_source"] or item.get("is_open_source")) else 0
    new_license = (item.get("license") or "").strip() or ex["license"]

    new_comm = ex["commercial_ok"]
    inc_comm = item.get("commercial_ok")
    if inc_comm in VALID_COMMERCIAL:
        if ex["commercial_ok"] == "Check License" or (inc_comm in ("Yes", "No") and ex["commercial_ok"] != inc_comm):
            new_comm = inc_comm

    new_run_tiers = _merge_list_unique(ex["run_tiers"], _parse_json_field(item.get("run_tiers"), []))
    new_vram = ex["vram_tier"]
    if item.get("vram_tier") in VALID_VRAM and (ex["vram_tier"] == "Unknown" or item.get("vram_tier") != "Unknown"):
        if ex["vram_tier"] == "Unknown" or force_verdict:
            new_vram = item["vram_tier"]

    new_where_notes = _prefer_richer(ex["where_to_run_notes"], item.get("where_to_run_notes") or "", force=force_verdict)

    # Leaderboard updates
    new_lb_cat = (item.get("leaderboard_category") or "").strip() or ex["leaderboard_category"]
    new_lb_score = item.get("leaderboard_score") if item.get("leaderboard_score") is not None else ex["leaderboard_score"]
    new_lb_rank = item.get("leaderboard_rank") if item.get("leaderboard_rank") is not None else ex["leaderboard_rank"]

    if ex["leaderboard_rank"] != new_lb_rank or ex["leaderboard_score"] != new_lb_score:
        if new_lb_rank is not None:
            diffs.append(
                {
                    "item_id": item_id,
                    "name": name,
                    "domain": new_domain,
                    "change": "rank_changed",
                    "detail": f"#{ex['leaderboard_rank']} ({ex['leaderboard_score']}) -> #{new_lb_rank} ({new_lb_score}) in {new_lb_cat}",
                }
            )
            changed = True

    new_summary = _prefer_richer(ex["summary"], item.get("summary") or "")
    new_verdict = _prefer_richer(ex["verdict"], item.get("verdict") or "", force=force_verdict)
    if new_verdict != ex["verdict"] and new_verdict:
        diffs.append({"item_id": item_id, "name": name, "domain": new_domain, "change": "verdict_updated", "detail": new_verdict[:120]})
        changed = True

    new_pros = _merge_list_unique(ex["pros"], _parse_json_field(item.get("pros"), []))
    new_cons = _merge_list_unique(ex["cons"], _parse_json_field(item.get("cons"), []))

    link_fields = [
        "official_url",
        "github_url",
        "huggingface_url",
        "comfyui_workflow_url",
        "gguf_url",
        "paper_url",
        "ai_search_io_url",
    ]
    merged_links: dict[str, str] = {}
    added_link_names: list[str] = []
    for lf in link_fields:
        inc_val = (item.get(lf) or "").strip()
        ex_val = (ex.get(lf) or "").strip()
        if inc_val and not ex_val:
            merged_links[lf] = inc_val
            added_link_names.append(lf.replace("_url", ""))
            changed = True
        else:
            merged_links[lf] = ex_val or inc_val
    if added_link_names:
        diffs.append({"item_id": item_id, "name": name, "domain": new_domain, "change": "links_added", "detail": ", ".join(added_link_names)})

    new_extra_links = _merge_list_unique(
        ex["extra_links"],
        _parse_json_field(item.get("extra_links"), []),
        key_fn=lambda x: x.get("url") if isinstance(x, dict) else str(x),
    )
    if len(new_extra_links) > len(ex["extra_links"]):
        changed = True

    new_source_videos = _merge_list_unique(
        ex["source_videos"],
        _parse_json_field(item.get("source_videos"), []),
        key_fn=lambda x: f"{x.get('video_id')}:{x.get('timestamp_sec', 0)}" if isinstance(x, dict) else str(x),
    )
    if len(new_source_videos) > len(ex["source_videos"]):
        changed = True

    new_release = (item.get("release_date") or "").strip() or ex["release_date"]
    new_flags = _merge_csv_flags(ex["source_flags"], item.get("source_flags") or "")

    # User fields preserved unless explicitly requested
    new_user_status = ex["user_status"]
    if (not preserve_user_fields or ex["user_status"] == "inbox") and item.get("user_status") in VALID_STATUS:
        if not preserve_user_fields or item.get("user_status") != "inbox":
            new_user_status = item["user_status"]

    new_user_notes = ex["user_notes"]
    if not preserve_user_fields and "user_notes" in item:
        new_user_notes = item["user_notes"] or ""

    new_pinned = 1 if (ex["is_pinned"] or (not preserve_user_fields and item.get("is_pinned"))) else 0

    if (
        new_creator != ex["creator"]
        or new_domain != ex["domain"]
        or new_open != ex["is_open_source"]
        or new_license != ex["license"]
        or new_summary != ex["summary"]
        or new_run_tiers != ex["run_tiers"]
        or new_vram != ex["vram_tier"]
        or new_flags != ex["source_flags"]
        or new_user_status != ex["user_status"]
    ):
        changed = True

    if not changed:
        return "unchanged", []

    conn.execute(
        """
        UPDATE items SET
            name = ?, creator = ?, domain = ?, sub_category = ?,
            is_open_source = ?, license = ?, commercial_ok = ?,
            run_tiers = ?, vram_tier = ?, where_to_run_notes = ?,
            leaderboard_category = ?, leaderboard_score = ?, leaderboard_rank = ?,
            summary = ?, verdict = ?, pros = ?, cons = ?,
            official_url = ?, github_url = ?, huggingface_url = ?,
            comfyui_workflow_url = ?, gguf_url = ?, paper_url = ?, ai_search_io_url = ?,
            extra_links = ?, source_videos = ?,
            release_date = ?, last_updated_at = ?, source_flags = ?,
            user_status = ?, user_notes = ?, is_pinned = ?
        WHERE id = ?
        """,
        (
            name,
            new_creator,
            new_domain,
            new_sub,
            new_open,
            new_license,
            new_comm,
            json.dumps(new_run_tiers),
            new_vram,
            new_where_notes,
            new_lb_cat,
            new_lb_score,
            new_lb_rank,
            new_summary,
            new_verdict,
            json.dumps(new_pros),
            json.dumps(new_cons),
            merged_links["official_url"],
            merged_links["github_url"],
            merged_links["huggingface_url"],
            merged_links["comfyui_workflow_url"],
            merged_links["gguf_url"],
            merged_links["paper_url"],
            merged_links["ai_search_io_url"],
            json.dumps(new_extra_links),
            json.dumps(new_source_videos),
            new_release,
            now,
            new_flags,
            new_user_status,
            new_user_notes,
            new_pinned,
            item_id,
        ),
    )
    return "updated", diffs


def query_items(
    conn: sqlite3.Connection,
    *,
    domain: str | None = None,
    include_archived: bool = False,
    q: str | None = None,
    open_source: bool | None = None,
    commercial_ok: str | None = None,
    run_tier: str | None = None,
    vram_tier: str | None = None,
    fits_4gb: bool = False,
    has_comfyui: bool = False,
    has_gguf: bool = False,
    has_github: bool = False,
    has_verdict: bool = False,
    status: str | None = None,
    days: int | None = None,
    sort: str = "updated",
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []

    if domain and domain != "all":
        clauses.append("domain = ?")
        params.append(domain)
    elif not include_archived:
        placeholders = ",".join("?" for _ in ACTIVE_DOMAINS)
        clauses.append(f"domain IN ({placeholders})")
        params.extend(ACTIVE_DOMAINS)

    if q:
        like = f"%{q.strip()}%"
        clauses.append(
            "(name LIKE ? OR creator LIKE ? OR sub_category LIKE ? OR summary LIKE ? OR verdict LIKE ? OR where_to_run_notes LIKE ?)"
        )
        params.extend([like] * 6)

    if open_source is True:
        clauses.append("is_open_source = 1")
    elif open_source is False:
        clauses.append("is_open_source = 0")

    if commercial_ok:
        clauses.append("commercial_ok = ?")
        params.append(commercial_ok)

    if run_tier:
        clauses.append("run_tiers LIKE ?")
        params.append(f"%{run_tier}%")

    if vram_tier:
        clauses.append("vram_tier = ?")
        params.append(vram_tier)

    if fits_4gb:
        clauses.append("vram_tier IN ('CPU-only', '<= 4GB')")

    if has_comfyui:
        clauses.append("(comfyui_workflow_url != '' OR extra_links LIKE '%comfyui%')")

    if has_gguf:
        clauses.append("(gguf_url != '' OR extra_links LIKE '%gguf%')")

    if has_github:
        clauses.append("github_url != ''")

    if has_verdict:
        clauses.append("verdict != ''")

    if status:
        clauses.append("user_status = ?")
        params.append(status)

    if days and days > 0:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
        clauses.append("(release_date >= ? OR last_updated_at >= ?)")
        params.extend([cutoff, cutoff])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    order_map = {
        "updated": "is_pinned DESC, COALESCE(NULLIF(release_date, ''), substr(last_updated_at, 1, 10)) DESC, last_updated_at DESC",
        "score": "is_pinned DESC, CASE WHEN leaderboard_score IS NULL THEN 1 ELSE 0 END, leaderboard_score DESC, name ASC",
        "name": "is_pinned DESC, name COLLATE NOCASE ASC",
        "rank": "is_pinned DESC, CASE WHEN leaderboard_rank IS NULL THEN 1 ELSE 0 END, leaderboard_rank ASC, name ASC",
    }
    order_sql = order_map.get(sort, order_map["updated"])

    rows = conn.execute(f"SELECT * FROM items {where_sql} ORDER BY {order_sql}", params).fetchall()
    return [row_to_dict(r) for r in rows]


def _item_to_markdown(item: dict[str, Any]) -> str:
    tags = [
        f"ai-radar/{item['domain']}",
        "open-source" if item["is_open_source"] else "proprietary",
    ]
    if item["user_status"] and item["user_status"] != "inbox":
        tags.append(f"status/{item['user_status']}")

    lines = [
        "---",
        f'title: "{item["name"].replace(chr(34), "")}"',
        f'creator: "{item.get("creator", "").replace(chr(34), "")}"',
        f'domain: "{item["domain"]}"',
        f'sub_category: "{item.get("sub_category", "")}"',
        f'open_source: {str(bool(item["is_open_source"])).lower()}',
        f'license: "{item.get("license", "")}"',
        f'commercial_ok: "{item.get("commercial_ok", "")}"',
        f'vram_tier: "{item.get("vram_tier", "")}"',
        f'status: "{item.get("user_status", "inbox")}"',
        f'release_date: "{item.get("release_date", "")}"',
        f'tags: [{", ".join(tags)}]',
        "---",
        "",
        f"# {item['name']}",
    ]
    if item.get("creator"):
        lines.append(f"**Creator:** {item['creator']}  ")
    lines.append(f"**Domain:** {item.get('domain_label', item['domain'])} ({item.get('sub_category') or 'General'})  ")
    if item.get("leaderboard_score") is not None:
        lines.append(
            f"**ai-search.io Rank:** #{item.get('leaderboard_rank') or '?'} "
            f"(Score: {item['leaderboard_score']}, {item.get('leaderboard_category', '')})  "
        )
    lines.append("")

    if item.get("summary"):
        lines.extend(["## Summary", item["summary"], ""])
    if item.get("verdict"):
        lines.extend(["## AI Search Verdict", item["verdict"], ""])
    if item.get("pros"):
        lines.append("## Pros")
        lines.extend(f"- {p}" for p in item["pros"])
        lines.append("")
    if item.get("cons"):
        lines.append("## Cons / Gotchas")
        lines.extend(f"- {c}" for c in item["cons"])
        lines.append("")

    lines.extend(["## Where to Run It"])
    if item.get("run_tiers"):
        lines.append(f"- **Tiers:** {', '.join(item['run_tiers'])}")
    lines.append(f"- **VRAM / Hardware:** {item.get('vram_tier', 'Unknown')}")
    lines.append(f"- **Commercial Use:** {item.get('commercial_ok', 'Check License')} ({item.get('license') or 'unspecified'})")
    if item.get("where_to_run_notes"):
        lines.append(f"- **Notes:** {item['where_to_run_notes']}")
    lines.append("")

    link_pairs = [
        ("Official Site", item.get("official_url")),
        ("GitHub", item.get("github_url")),
        ("Hugging Face", item.get("huggingface_url")),
        ("ComfyUI Workflow", item.get("comfyui_workflow_url")),
        ("GGUF Quant", item.get("gguf_url")),
        ("Paper / arXiv", item.get("paper_url")),
        ("ai-search.io", item.get("ai_search_io_url")),
    ]
    active_links = [(lbl, url) for lbl, url in link_pairs if url]
    for ex_l in item.get("extra_links") or []:
        if isinstance(ex_l, dict) and ex_l.get("url"):
            active_links.append((ex_l.get("label") or ex_l.get("type") or "Link", ex_l["url"]))
    if active_links:
        lines.append("## Links")
        lines.extend(f"- [{lbl}]({url})" for lbl, url in active_links)
        lines.append("")

    if item.get("source_videos"):
        lines.append("## Source Videos (@theAIsearch)")
        for sv in item["source_videos"]:
            if isinstance(sv, dict) and sv.get("url"):
                ts = f" @ {sv['timestamp_sec']}s" if sv.get("timestamp_sec") else ""
                lines.append(f"- [{sv.get('title') or sv.get('video_id')}]({sv['url']}) ({sv.get('published_at', '')}{ts})")
        lines.append("")

    if item.get("user_notes"):
        lines.extend(["## My Notes", item["user_notes"], ""])

    return "\n".join(lines).strip() + "\n"


def export_markdown(
    conn: sqlite3.Connection,
    *,
    item_id: str | None = None,
    domain: str | None = None,
    status: str | None = None,
    save_to_disk: bool = True,
) -> tuple[str, str]:
    """Return (filename, markdown_content)."""
    if item_id:
        row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise KeyError(f"Item not found: {item_id}")
        item = row_to_dict(row)
        content = _item_to_markdown(item)
        filename = f"{item['id']}.md"
    else:
        items = query_items(
            conn,
            domain=domain if domain and domain != "all" else None,
            status=status or None,
            include_archived=False,
        )
        label = domain or status or "all"
        header = [
            f"# AI Radar Export — {label}",
            f"_Generated: {utc_now_iso()} | Items: {len(items)}_",
            "",
            "---",
            "",
        ]
        blocks = [_item_to_markdown(it) for it in items]
        content = "\n".join(header) + "\n---\n\n".join(blocks)
        filename = f"ai-radar-{slugify(label)}.md"

    if save_to_disk:
        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        (EXPORTS_DIR / filename).write_text(content, encoding="utf-8")

    return filename, content
