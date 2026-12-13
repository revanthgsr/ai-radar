"""Sync module for ai-search.io (__NEXT_DATA__ SSR scraping, zero ads)."""

from __future__ import annotations

import json
import re
import time
from typing import Any

import requests
from bs4 import BeautifulSoup

from db import slugify, upsert_item

BASE_URL = "https://ai-search.io"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AI-Radar/1.0"}

# Map leaderboard routes -> (domain, sub_category, leaderboard_label)
LEADERBOARD_ROUTES: dict[str, tuple[str, str, str]] = {
    "/leaderboard/llms": ("llm", "LLM", "LLMs"),
    "/leaderboard/text-to-image": ("image", "Text to Image", "Text to Image"),
    "/leaderboard/image-editing": ("image", "Image Editing", "Image Editing"),
    "/leaderboard/text-to-video": ("video", "Text to Video", "Text to Video"),
    "/leaderboard/image-to-video": ("video", "Image to Video", "Image to Video"),
    "/leaderboard/body-animation": ("video", "Body Animation", "Full Body Animation"),
    # Hidden by default (archived domains, still stored & toggleable):
    "/leaderboard/text-to-speech": ("speech", "Text to Speech", "Text to Speech"),
    "/leaderboard/speech-to-text": ("speech", "Speech to Text", "Speech to Text"),
    "/leaderboard/voice-conversion": ("speech", "Voice Conversion", "Voice Conversion"),
    "/leaderboard/text-to-music": ("speech", "Music Generation", "Text to Music"),
    "/leaderboard/3d-model-generation": ("3d", "3D Generation", "3D Model Generation"),
}

# Directory search slugs -> default domain hint
DIRECTORY_ROUTES: list[tuple[str, str, str]] = [
    ("/search/open-source", "llm", "Open Source"),
    ("/search/llm", "llm", "LLM"),
    ("/search/agent", "harnesses", "Agent"),
    ("/search/coding", "harnesses", "Coding"),
    ("/search/image", "image", "Image"),
    ("/search/video", "video", "Video"),
    ("/search/research", "research", "Research"),
]

OPEN_CREATORS = {
    "alibaba",
    "qwen",
    "deepseek",
    "meta",
    "mistral",
    "zhipu",
    "z.ai",
    "zai",
    "minimax",
    "black forest labs",
    "bfl",
    "tencent",
    "bytedance",
    "bytedance seed",
    "moonshot",
    "kimi",
    "inclusionai",
    "ling",
    "stepfun",
    "allenai",
    "ai2",
    "nous research",
    "nvidia",
    "hugging face",
    "stability ai",
    "lightricks",
    "wan",
    "kuaishou",
    "step",
}


def _fetch_next_data(path: str, timeout: int = 20) -> dict[str, Any] | None:
    url = f"{BASE_URL}{path}"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=timeout)
        if resp.status_code != 200:
            return None
        soup = BeautifulSoup(resp.text, "html.parser")
        tag = soup.find("script", id="__NEXT_DATA__")
        if not tag or not tag.string:
            return None
        data = json.loads(tag.string)
        return data.get("props", {}).get("pageProps", {})
    except Exception:
        return None


def _format_date(val: Any) -> str:
    if not val:
        return ""
    if isinstance(val, (int, float)):
        from datetime import datetime, timezone

        ts = float(val)
        if ts > 1e12:
            ts /= 1000.0
        try:
            return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
        except Exception:
            return ""
    return str(val).strip()[:10]


def _strip_html(html: str) -> str:
    if not html:
        return ""
    soup = BeautifulSoup(html, "html.parser")
    text = soup.get_text(" ", strip=True)
    return re.sub(r"\s+", " ", text).strip()


def _infer_domain_from_tags(tags: list[str], default_domain: str, text_blob: str = "") -> str:
    low_tags = {t.lower() for t in tags}
    low_text = (text_blob or "").lower()
    if any(k in low_text for k in ("robotics", "humanoid", "unitree", "omniverse", "embodied", "isaac")):
        return "robotics"
    if any(k in low_text for k in ("world model", "genie 4", "abot-world", "worldplay", "world simulation")):
        return "world_models"
    if any(k in low_text for k in ("dna", "genome", "protein", "enzyme", "organoid", "wetware", "biology")):
        return "bio"
    if any(k in low_text for k in ("cybersecurity", "cryptography", "reverse engineering", "ghidra", "decompile")):
        return "cyber"
    if any(k in low_tags for k in ("agent", "agents", "coding", "developer", "cli", "ide")):
        return "harnesses"
    if any(k in low_tags for k in ("automation", "workflow", "n8n", "zapier")):
        return "workflows"
    if any(k in low_tags for k in ("image", "text-to-image", "image editing", "comfyui")):
        return "image"
    if any(k in low_tags for k in ("video", "text-to-video", "image-to-video")):
        return "video"
    if any(k in low_tags for k in ("notes", "obsidian", "knowledge", "productivity")):
        return "knowledge"
    if any(k in low_tags for k in ("speech", "voice", "tts", "audio", "music")):
        return "speech"
    if any(k in low_tags for k in ("3d", "3d model")):
        return "3d"
    if any(k in low_tags for k in ("research", "paper", "arxiv")):
        return "research"
    return default_domain


def _infer_open_source(creator: str, name: str, app_url: str, tags: list[str], text_blob: str = "") -> bool:
    low_tags = " ".join(tags).lower()
    low_url = (app_url or "").lower()
    low_text = (text_blob or "").lower()
    low_creator = (creator or "").lower()
    low_name = (name or "").lower()
    if "open-source" in low_tags or "open source" in low_tags or "open-weights" in low_text or "apache" in low_text or "mit license" in low_text:
        return True
    if "github.com/" in low_url or "huggingface.co/" in low_url:
        return True
    if any(c in low_creator for c in OPEN_CREATORS) and not any(p in low_name for p in ("gpt-", "gpt ", "claude", "gemini", "grok")):
        if "flux" in low_name and "pro" in low_name:
            return False
        return True
    return False


def _infer_run_profile(is_open: bool, domain: str, text_blob: str) -> tuple[list[str], str, str]:
    low = (text_blob or "").lower()
    tiers: list[str] = []
    vram = "Unknown"
    if is_open:
        tiers.append("Free Cloud GPU / Free API")
        tiers.append("Pay-Per-Use GPU / API")
        if domain in ("harnesses", "workflows", "knowledge"):
            tiers.append("Laptop / Cheap CPU VPS")
            vram = "CPU-only"
        elif any(x in low for x in ("0.5b", "1b", "3b", "4b", "7b", "8b", "9b", "gguf", "low vram", "8gb")):
            vram = "<= 8GB"
        elif any(x in low for x in ("12b", "14b", "20b", "24b", "27b", "32b", "35b", "flux", "wan")):
            vram = "12-16GB"
        elif any(x in low for x in ("70b", "100b", "200b", "400b", "671b", "moe")):
            vram = "24GB+"
    else:
        tiers.append("Paid Cloud / API")
        if "free" in low:
            tiers.insert(0, "Free Cloud GPU / Free API")
        vram = "Cloud-only"
    return tiers, vram, ""


def sync_leaderboards(conn, diffs: list[dict[str, Any]]) -> tuple[int, int]:
    added = 0
    updated = 0
    for path, (domain, sub_cat, lb_label) in LEADERBOARD_ROUTES.items():
        pp = _fetch_next_data(path)
        if not pp or not isinstance(pp.get("models"), list):
            continue
        models = sorted(
            pp["models"],
            key=lambda m: float(m.get("elo") or 0),
            reverse=True,
        )
        for idx, m in enumerate(models, start=1):
            name = (m.get("model") or "").strip()
            if not name:
                continue
            creator = (m.get("creator") or "").strip()
            score = m.get("elo")
            is_open = _infer_open_source(creator, name, "", [], name)
            run_tiers, vram_tier, _ = _infer_run_profile(is_open, domain, name)
            item = {
                "id": slugify(name),
                "name": name,
                "creator": creator,
                "domain": domain,
                "sub_category": sub_cat,
                "is_open_source": is_open,
                "commercial_ok": "Check License" if is_open else "Paid/API",
                "run_tiers": run_tiers,
                "vram_tier": vram_tier,
                "leaderboard_category": lb_label,
                "leaderboard_score": score,
                "leaderboard_rank": idx,
                "ai_search_io_url": f"{BASE_URL}{path}",
                "source_flags": "ai-search.io",
            }
            action, item_diffs = upsert_item(conn, item)
            if action == "added":
                added += 1
            elif action == "updated":
                updated += 1
            diffs.extend(item_diffs)
        time.sleep(0.15)
    return added, updated


def sync_directory(conn, diffs: list[dict[str, Any]], max_detail_fetches: int = 35) -> tuple[int, int]:
    added = 0
    updated = 0
    seen_slugs: dict[str, tuple[str, str]] = {}

    for path, default_domain, default_sub in DIRECTORY_ROUTES:
        pp = _fetch_next_data(path)
        if not pp or not isinstance(pp.get("tools"), list):
            continue
        for t in pp["tools"]:
            # CRITICAL: exclude all sponsored/featured ad placements
            if t.get("featured") is True:
                continue
            slug = (t.get("_id") or "").strip()
            if not slug or slug in seen_slugs:
                continue
            seen_slugs[slug] = (default_domain, default_sub)

    fetched = 0
    for slug, (default_domain, default_sub) in list(seen_slugs.items()):
        if fetched >= max_detail_fetches:
            break
        pp = _fetch_next_data(f"/tool/{slug}")
        fetched += 1
        if not pp or not isinstance(pp.get("tool"), dict):
            continue
        t = pp["tool"]
        if t.get("featured") is True:
            continue
        name = (t.get("app_name") or "").strip()
        if not name:
            continue
        app_url = (t.get("app_url") or "").strip()
        tags = [str(x) for x in (t.get("tags") or []) if x]
        for extra_tag in (t.get("tag1"), t.get("tag2")):
            if extra_tag and extra_tag not in tags:
                tags.append(str(extra_tag))

        desc_text = _strip_html(t.get("description") or "")
        features_raw = t.get("features") or ""
        if isinstance(features_raw, list):
            features_list = [_strip_html(str(f)) for f in features_raw if f]
        else:
            features_list = [s.strip() for s in _strip_html(str(features_raw)).split("•") if s.strip()]

        domain = _infer_domain_from_tags(tags, default_domain, f"{name} {desc_text}")
        is_open = _infer_open_source("", name, app_url, tags, desc_text)
        price = (t.get("price") or "").strip()
        run_tiers, vram_tier, _ = _infer_run_profile(is_open, domain, f"{desc_text} {price}")

        github_url = app_url if "github.com/" in app_url.lower() else ""
        hf_url = app_url if "huggingface.co/" in app_url.lower() else ""
        official_url = app_url if (app_url and not github_url and not hf_url) else ""

        commercial = "Check License"
        if not is_open:
            commercial = "Paid/API" if price.lower() in ("paid", "freemium") else "Check License"
        elif any(k in desc_text.lower() for k in ("apache 2.0", "mit license", "apache-2.0")):
            commercial = "Yes"

        item = {
            "id": slugify(name),
            "name": name,
            "domain": domain,
            "sub_category": (t.get("tag1") or default_sub).strip(),
            "is_open_source": is_open,
            "commercial_ok": commercial,
            "run_tiers": run_tiers,
            "vram_tier": vram_tier,
            "summary": desc_text[:500],
            "pros": features_list[:4],
            "official_url": official_url,
            "github_url": github_url,
            "huggingface_url": hf_url,
            "ai_search_io_url": f"{BASE_URL}/tool/{slug}",
            "release_date": _format_date(t.get("date")),
            "source_flags": "ai-search.io",
        }
        action, item_diffs = upsert_item(conn, item)
        if action == "added":
            added += 1
        elif action == "updated":
            updated += 1
        diffs.extend(item_diffs)
        time.sleep(0.12)

    return added, updated


def sync_papers(conn, diffs: list[dict[str, Any]]) -> tuple[int, int]:
    added = 0
    updated = 0
    pp = _fetch_next_data("/papers")
    if not pp or not isinstance(pp.get("initialpapers"), list):
        return 0, 0

    for p in pp["initialpapers"]:
        title = (p.get("title") or "").strip()
        slug = (p.get("_id") or "").strip()
        if not title:
            continue
        abstract = _strip_html(p.get("abstract") or p.get("summary") or "")
        low = f"{title} {abstract}".lower()
        if any(k in low for k in ("robot", "humanoid", "unitree", "manipulation", "embodied", "cosmos", "isaac")):
            domain = "robotics"
        elif any(k in low for k in ("world model", "genie", "world simulation", "abot-world", "worldplay")):
            domain = "world_models"
        elif any(k in low for k in ("dna", "genome", "protein", "enzyme", "organoid", "wetware", "biology")):
            domain = "bio"
        elif any(k in low for k in ("cybersecurity", "cryptography", "reverse engineering", "ghidra", "decompile")):
            domain = "cyber"
        else:
            domain = "research"
        paper_url = p.get("arxiv_url") or p.get("url") or (f"{BASE_URL}/papers/{slug}" if slug else "")
        item = {
            "id": slugify(title[:70]),
            "name": title,
            "domain": domain,
            "sub_category": "Research Paper",
            "is_open_source": True,
            "commercial_ok": "Check License",
            "run_tiers": ["Free Cloud GPU / Free API"],
            "vram_tier": "Unknown",
            "summary": abstract[:500],
            "paper_url": paper_url,
            "ai_search_io_url": f"{BASE_URL}/papers/{slug}" if slug else f"{BASE_URL}/papers",
            "release_date": _format_date(p.get("date")),
            "source_flags": "ai-search.io",
        }
        action, item_diffs = upsert_item(conn, item)
        if action == "added":
            added += 1
        elif action == "updated":
            updated += 1
        diffs.extend(item_diffs)
    return added, updated


def sync_all_ai_search_io(conn, max_detail_fetches: int = 35) -> dict[str, Any]:
    diffs: list[dict[str, Any]] = []
    lb_a, lb_u = sync_leaderboards(conn, diffs)
    dir_a, dir_u = sync_directory(conn, diffs, max_detail_fetches=max_detail_fetches)
    pap_a, pap_u = sync_papers(conn, diffs)
    conn.commit()
    return {
        "added": lb_a + dir_a + pap_a,
        "updated": lb_u + dir_u + pap_u,
        "diffs": diffs,
    }
