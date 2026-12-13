"""Automated cloud distillation of pending @theAIsearch videos via Gemini Interactions API."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from db import DATA_DIR, get_connection, init_db, slugify
from sync.distill import PENDING_PATH, apply_enrichment_file

AUTO_ENRICH_PATH = DATA_DIR / "auto_enrichment.json"

DomainLiteral = Literal[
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
    "speech",
    "3d",
]

CommercialLiteral = Literal["Yes", "No", "Check License", "Paid/API"]
VramLiteral = Literal["CPU-only", "<= 4GB", "<= 8GB", "12-16GB", "24GB+", "Cloud-only", "Unknown"]


class ExtraLink(BaseModel):
    label: str
    url: str
    type: str = "official"


class DistilledItem(BaseModel):
    name: str = Field(description="Clean product, model, paper, or harness name.")
    creator: str = Field(default="", description="Organization or author.")
    domain: DomainLiteral = Field(description="Primary AI Radar domain.")
    sub_category: str = Field(default="", description="Short 2-5 word sub-category.")
    is_open_source: bool = Field(default=False, description="True if open-weights or open-source code.")
    license: str = Field(default="", description="License name if stated (e.g. MIT, Apache-2.0, Proprietary).")
    commercial_ok: CommercialLiteral = Field(default="Check License")
    run_tiers: list[str] = Field(
        default_factory=list,
        description="Subset of: 'Laptop / Cheap CPU VPS', 'Free Cloud GPU / Free API', 'Pay-Per-Use GPU / API', 'Paid Cloud / API'.",
    )
    vram_tier: VramLiteral = Field(default="Unknown")
    where_to_run_notes: str = Field(default="", description="Practical deployment/hardware notes (GGUF size, Colab, API, etc.).")
    summary: str = Field(default="", description="Concise 1-2 sentence technical summary.")
    verdict: str = Field(default="", description="Qualitative verdict & benchmarks/gotchas mentioned in the video.")
    pros: list[str] = Field(default_factory=list)
    cons: list[str] = Field(default_factory=list)
    official_url: str = Field(default="")
    github_url: str = Field(default="")
    huggingface_url: str = Field(default="")
    comfyui_workflow_url: str = Field(default="")
    gguf_url: str = Field(default="")
    paper_url: str = Field(default="")
    extra_links: list[ExtraLink] = Field(default_factory=list)
    timestamp_sec: int = Field(default=0, description="Chapter start second in this video, if known.")


class VideoEnrichmentResult(BaseModel):
    items: list[DistilledItem] = Field(default_factory=list)


PROMPT_TEMPLATE = """You are distilling an AI Search (@theAIsearch) YouTube video into structured entries for a personal AI Radar database.

Extract ONLY real tools, models, agent harnesses, workflow frameworks, robotics/world-model systems, bio/cyber tools, or major research papers actually covered in this video.
Skip sponsors/ads (e.g., Higgsfield, Luma, Abacus/ChatLLM, Amazon affiliate links, NVIDIA GPU promo links).
Route items carefully into the right domain:
- llm: language models, VLMs, coding/reasoning LLMs
- harnesses: agent harnesses, coding CLIs, MCP servers (non-security), multi-agent frameworks
- workflows: workflow orchestrators (n8n, Comfy Agent, automation tools)
- image: image generation/editing, SVG, segmentation, ComfyUI image tools
- video: video generation/editing/upscaling
- world_models: interactive/playable 3D/4D world simulations
- robotics: humanoid robots, VLA policies, Isaac/Omniverse, motion retargeting
- bio: DNA, genomics, proteins, enzymes, wetware/organoids
- cyber: cybersecurity, cryptography, reverse engineering (Ghidra/IDA MCP), agent security
- knowledge: Obsidian, RAG, personal knowledge tools
- research: foundational AI papers (math, interpretability, attention/KV efficiency)
- speech / 3d: only include if major release

Use vram_tier "<= 4GB" whenever a model/GGUF explicitly fits 4GB VRAM or is <4GB; use "CPU-only" for harnesses/APIs/software tools without local GPU needs; use "Cloud-only" for closed SaaS/APIs.
Match extracted_links to the corresponding items accurately (github_url, huggingface_url, comfyui_workflow_url, gguf_url, paper_url, official_url).
If the transcript is empty, rely on chapters, description_excerpt, and extracted_links without inventing unstated verdicts.

Video metadata:
{video_json}
"""


def main() -> int:
    init_db()
    if not PENDING_PATH.exists():
        print("No pending_enrichment.json found; skipping.")
        return 0

    pending = json.loads(PENDING_PATH.read_text(encoding="utf-8"))
    videos = pending.get("videos") or []
    if not videos:
        print("0 pending videos to enrich.")
        return 0

    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        print("GEMINI_API_KEY not set; skipping LLM distillation (deterministic RSS/ai-search.io sync still preserved).")
        return 0

    from google import genai

    client = genai.Client(api_key=api_key)
    all_items: list[dict] = []
    enriched_vids: list[str] = []

    for v in videos:
        vid = v["video_id"]
        prompt = PROMPT_TEMPLATE.format(video_json=json.dumps(v, ensure_ascii=False))
        try:
            interaction = client.interactions.create(
                model="gemini-4-hydrogen",
                input=prompt,
                response_format={
                    "type": "text",
                    "mime_type": "application/json",
                    "schema": VideoEnrichmentResult.model_json_schema(),
                },
                store=False,
            )
            parsed = VideoEnrichmentResult.model_validate_json(interaction.output_text)
            for item in parsed.items:
                d = item.model_dump()
                ts = int(d.pop("timestamp_sec", 0) or 0)
                t_param = f"&t={ts}s" if ts > 0 else ""
                d["id"] = slugify(d["name"])
                d["release_date"] = v.get("published_at") or ""
                d["source_flags"] = "youtube"
                d["source_videos"] = [
                    {
                        "video_id": vid,
                        "title": v.get("title", ""),
                        "published_at": v.get("published_at", ""),
                        "timestamp_sec": ts,
                        "url": f"https://www.youtube.com/watch?v={vid}{t_param}",
                    }
                ]
                all_items.append(d)
            enriched_vids.append(vid)
            print(f"Distilled {vid}: {len(parsed.items)} items")
        except Exception as exc:
            print(f"Warning: failed to enrich {vid}: {exc}", file=sys.stderr)

    if not enriched_vids:
        print("No videos enriched cleanly.")
        return 0

    payload = {"enriched_video_ids": enriched_vids, "items": all_items}
    AUTO_ENRICH_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    conn = get_connection()
    try:
        res = apply_enrichment_file(conn, AUTO_ENRICH_PATH)
        print("Applied enrichment:", json.dumps(res))
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
