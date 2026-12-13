"""YouTube sync module for @theAIsearch (UCIgnGlGkVRhd4qNFcEwLL4A)."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests

from db import DATA_DIR, utc_now_iso

CHANNEL_ID = "UCIgnGlGkVRhd4qNFcEwLL4A"
CHANNEL_VIDEOS_URL = "https://www.youtube.com/@theAIsearch/videos"
RSS_URL = f"https://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL_ID}"
RAW_VIDEOS_DIR = DATA_DIR / "raw_videos"

# Noise / sponsor / affiliate domains & handles to exclude from extracted links
EXCLUDED_DOMAINS = {
    "higgsfield.ai",
    "www.higgsfield.ai",
    "amzn.to",
    "ko-fi.com",
    "www.ko-fi.com",
    "aisearch.substack.com",
    "ai-search.io",
    "www.ai-search.io",
    "instagram.com",
    "www.instagram.com",
    "tiktok.com",
    "www.tiktok.com",
    "dell.com",
    "www.dell.com",
    "bit.ly",
    "geni.us",
}

ADAPTIVE_KEYWORDS = (
    "robot",
    "unitree",
    "omniverse",
    "tesla",
    "humanoid",
    "comfyui",
    "local",
    "open source",
    "open-source",
    "agent",
    "harness",
    "n8n",
    "obsidian",
    "workflow",
    "coding",
    "gguf",
    "flow",
    "vibe",
)


def _is_excluded_url(url: str) -> bool:
    low = url.lower()
    try:
        parsed = urlparse(low)
        host = parsed.netloc.split(":")[0]
    except Exception:
        return True
    if host in EXCLUDED_DOMAINS:
        return True
    if "x.com/aisearchio" in low or "twitter.com/aisearchio" in low:
        return True
    if "nvidia.com/en-us/geforce" in low and ("rtx" in low or "ref=" in low):
        return True
    if "youtube.com/@theaisearch" in low or "youtu.be/" in low or "youtube.com/watch" in low:
        return True
    if "youtube.com/channel/" in low:
        return True
    return False


def classify_link(url: str) -> str:
    low = url.lower()
    if "comfy-org" in low or "comfyui" in low or low.endswith(".json") or "/workflows/" in low:
        return "comfyui_workflow"
    if "gguf" in low:
        return "gguf"
    if "github.com/" in low or ".github.io" in low:
        return "github"
    if "huggingface.co/" in low:
        return "huggingface"
    if "arxiv.org/" in low:
        return "arxiv"
    return "official"


def parse_chapters(description: str) -> list[dict[str, Any]]:
    chapters: list[dict[str, Any]] = []
    pattern = re.compile(r"(?m)^\s*(?:(\d{1,2}):)?(\d{1,2}):(\d{2})\s+[-–—:]?\s*(.+?)\s*$")
    for match in pattern.finditer(description or ""):
        h_str, m_str, s_str, title = match.groups()
        h = int(h_str) if h_str else 0
        m = int(m_str)
        s = int(s_str)
        sec = h * 3600 + m * 60 + s
        chapters.append({"timestamp_sec": sec, "timestamp_str": f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}", "title": title.strip()})
    return chapters


def extract_links(description: str) -> list[dict[str, str]]:
    if not description:
        return []
    urls = re.findall(r"https?://[^\s<>()\"'\]]+", description)
    seen: set[str] = set()
    results: list[dict[str, str]] = []
    for raw in urls:
        url = raw.rstrip(".,;:!?)\"'")
        if url in seen or _is_excluded_url(url):
            continue
        seen.add(url)
        results.append({"url": url, "type": classify_link(url)})
    return results


def infer_video_type(title: str, duration_sec: int) -> str:
    low = (title or "").lower()
    if "ai news" in low:
        return "news_roundup"
    if any(k in low for k in ("local", "comfyui", "tutorial", "install", "gguf")):
        return "tutorial"
    if any(k in low for k in ("breakthrough", "paper", "hypothes", "self improvement", "math")):
        return "research_deep_dive"
    if duration_sec and duration_sec >= 1200:
        return "model_review"
    return "deep_dive"


def fetch_transcript(video_id: str) -> str:
    # 1. Try youtube-transcript-api (v1.x or v0.x)
    try:
        import youtube_transcript_api as yta

        api_cls = getattr(yta, "YouTubeTranscriptApi", None)
        if api_cls is not None:
            if hasattr(api_cls, "get_transcript"):
                segs = api_cls.get_transcript(video_id, languages=["en", "en-US", "en-GB"])
                return " ".join(s.get("text", "").strip() for s in segs if s.get("text"))
            else:
                client = api_cls()
                if hasattr(client, "fetch"):
                    fetched = client.fetch(video_id, languages=["en", "en-US", "en-GB"])
                    return " ".join(
                        (getattr(s, "text", None) or (s.get("text") if isinstance(s, dict) else "")).strip()
                        for s in fetched
                    )
    except Exception:
        pass

    # 2. Fallback: yt-dlp auto-captions
    try:
        import yt_dlp

        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "writesubtitles": True,
            "writeautomaticsub": True,
            "subtitleslangs": ["en"],
            "socket_timeout": 10,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
            subs = info.get("subtitles") or info.get("automatic_captions") or {}
            en_list = subs.get("en") or subs.get("en-orig") or []
            for fmt in en_list:
                if fmt.get("ext") in ("json3", "vtt", "srv1") and fmt.get("url"):
                    resp = requests.get(fmt["url"], timeout=15)
                    if resp.status_code == 200:
                        if fmt["ext"] == "json3":
                            data = resp.json()
                            words = []
                            for ev in data.get("events", []):
                                for seg in ev.get("segs", []):
                                    txt = (seg.get("utf8") or "").strip()
                                    if txt and txt != "\n":
                                        words.append(txt)
                            if words:
                                return re.sub(r"\s+", " ", " ".join(words)).strip()
                        else:
                            lines = [
                                ln.strip()
                                for ln in resp.text.splitlines()
                                if ln.strip() and not ln.startswith("WEBVTT") and "-->" not in ln and not ln.strip().isdigit()
                            ]
                            cleaned = re.sub(r"<[^>]+>", "", " ".join(lines))
                            cleaned = re.sub(r"\s+", " ", cleaned).strip()
                            if cleaned:
                                return cleaned
    except Exception:
        pass
    return ""


def fetch_rss_videos() -> list[dict[str, Any]]:
    resp = requests.get(RSS_URL, timeout=20)
    resp.raise_for_status()
    root = ET.fromstring(resp.text)
    ns = {
        "atom": "http://www.w3.org/2005/Atom",
        "yt": "http://www.youtube.com/xml/schemas/2015",
        "media": "http://search.yahoo.com/mrss/",
    }
    videos: list[dict[str, Any]] = []
    for entry in root.findall("atom:entry", ns):
        vid_el = entry.find("yt:videoId", ns)
        title_el = entry.find("atom:title", ns)
        pub_el = entry.find("atom:published", ns)
        desc_el = entry.find("media:group/media:description", ns)
        if vid_el is None or title_el is None:
            continue
        videos.append(
            {
                "video_id": vid_el.text.strip(),
                "title": title_el.text.strip(),
                "published_at": (pub_el.text.strip()[:10] if pub_el is not None and pub_el.text else ""),
                "description": (desc_el.text or "").strip() if desc_el is not None else "",
                "duration_sec": 0,
            }
        )
    return videos


def _fetch_video_metadata_ytdlp(video_id: str) -> dict[str, Any]:
    import yt_dlp

    ydl_opts = {"quiet": True, "no_warnings": True, "skip_download": True}
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
        upload_date = info.get("upload_date") or ""
        pub = f"{upload_date[:4]}-{upload_date[4:6]}-{upload_date[6:8]}" if len(upload_date) == 8 else ""
        return {
            "video_id": video_id,
            "title": (info.get("title") or "").strip(),
            "published_at": pub,
            "description": (info.get("description") or "").strip(),
            "duration_sec": int(info.get("duration") or 0),
        }


def fetch_backfill_candidates(days_recent: int = 95, max_scan: int = 100, max_adaptive: int = 12) -> list[dict[str, Any]]:
    """List last ~90 days of videos + older adaptive videos matching sparse domains."""
    import yt_dlp

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "playlistend": max_scan,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(CHANNEL_VIDEOS_URL, download=False)

    entries = info.get("entries") or []
    rss_map = {v["video_id"]: v for v in fetch_rss_videos()}

    cutoff_dt = datetime.now(timezone.utc) - timedelta(days=days_recent)
    recent: list[dict[str, Any]] = []
    adaptive: list[dict[str, Any]] = []

    for idx, ent in enumerate(entries):
        vid = (ent.get("id") or "").strip()
        title = (ent.get("title") or "").strip()
        if not vid or not title:
            continue
        duration = int(ent.get("duration") or 0)
        # Skip YouTube Shorts (<90s)
        if 0 < duration < 90:
            continue

        rss_item = rss_map.get(vid)
        pub_str = rss_item["published_at"] if rss_item else ""
        # flat-playlist rarely carries upload_date; first ~26 non-short uploads cover ~3 months
        is_recent = bool(rss_item) or idx < 28
        if pub_str:
            try:
                pub_dt = datetime.strptime(pub_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
                is_recent = pub_dt >= cutoff_dt
            except ValueError:
                pass

        candidate = {
            "video_id": vid,
            "title": title,
            "published_at": pub_str,
            "description": rss_item["description"] if rss_item else "",
            "duration_sec": duration,
        }
        if is_recent:
            recent.append(candidate)
        elif any(kw in title.lower() for kw in ADAPTIVE_KEYWORDS) and len(adaptive) < max_adaptive:
            adaptive.append(candidate)

    # Ensure any RSS entry missed by flat-playlist is included
    seen_ids = {c["video_id"] for c in recent + adaptive}
    for vid, v in rss_map.items():
        if vid not in seen_ids:
            recent.append(v)

    return recent + adaptive


def sync_youtube_videos(conn, *, mode: str = "weekly") -> dict[str, Any]:
    RAW_VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
    if mode == "backfill":
        candidates = fetch_backfill_candidates()
    else:
        candidates = fetch_rss_videos()

    existing_ids = {
        r["video_id"]
        for r in conn.execute("SELECT video_id FROM videos").fetchall()
    }

    processed = 0
    transcripts_fetched = 0

    for cand in candidates:
        vid = cand["video_id"]
        if vid in existing_ids:
            continue

        # Fetch full metadata if description or published_at is missing
        meta = dict(cand)
        if not meta.get("description") or not meta.get("published_at"):
            try:
                full_meta = _fetch_video_metadata_ytdlp(vid)
                for k, v in full_meta.items():
                    if v:
                        meta[k] = v
            except Exception:
                pass

        description = meta.get("description") or ""
        chapters = parse_chapters(description)
        links = extract_links(description)
        transcript = fetch_transcript(vid)
        has_tx = 1 if transcript else 0
        if has_tx:
            transcripts_fetched += 1

        video_type = infer_video_type(meta.get("title", ""), int(meta.get("duration_sec") or 0))
        now = utc_now_iso()

        raw_payload = {
            "video_id": vid,
            "url": f"https://www.youtube.com/watch?v={vid}",
            "title": meta.get("title", ""),
            "published_at": meta.get("published_at", ""),
            "duration_sec": int(meta.get("duration_sec") or 0),
            "video_type": video_type,
            "description": description,
            "chapters": chapters,
            "extracted_links": links,
            "transcript": transcript,
            "fetched_at": now,
        }
        (RAW_VIDEOS_DIR / f"{vid}.json").write_text(
            json.dumps(raw_payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )

        conn.execute(
            """
            INSERT OR REPLACE INTO videos (
                video_id, title, published_at, duration_sec, video_type,
                description, chapters_json, extracted_links_json,
                has_transcript, transcript_enriched, processed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (
                vid,
                meta.get("title", ""),
                meta.get("published_at", ""),
                int(meta.get("duration_sec") or 0),
                video_type,
                description,
                json.dumps(chapters),
                json.dumps(links),
                has_tx,
                now,
            ),
        )
        processed += 1

    conn.commit()
    return {
        "candidates": len(candidates),
        "new_videos_processed": processed,
        "transcripts_fetched": transcripts_fetched,
    }
