# AI Radar

A domain-first AI intelligence tracker that combines **ai-search.io** leaderboards, directory listings, and papers with **@theAIsearch** YouTube video breakdowns, GitHub/Hugging Face links, ComfyUI/GGUF resources, and qualitative verdicts—hosted statically on **GitHub Pages** and refreshed automatically every week via **GitHub Actions**.

## Features

- **Organized by Domain (Not Episode Lists):**
  - Open-Source & Frontier LLMs, Agent Harnesses & Coding, Workflow & Automation, Image & ComfyUI, Video & Creative, World Models & Sim, Robotics & Physical AI, Bio/DNA & Wetware, Cybersecurity & Rev-Eng, Knowledge & Productivity, and Key Research (with Speech & 3D toggleable).
- **Hardware & Deployment Filtering:**
  - Filter by `Fits 4GB GPU` (`CPU-only` / `<= 4GB` VRAM), `Open Source`, `Commercial OK`, `ComfyUI`, `GGUF`, `Has Verdict`, `Where to Run` tiers, and `VRAM` class.
- **Zero-Backend Personal Tracking:**
  - Mark items (`Explore Next`, `Trying`, `Using`, `Skip`), pin favorites, add custom tools, and write notes—persisted in your browser's `localStorage` with 1-click **Obsidian `.md` export**.
- **Weekly Cloud Sync (`GitHub Actions`):**
  - Automatically pulls updates from `ai-search.io` and new `@theAIsearch` YouTube uploads, distills transcripts using the Gemini API (`google-genai`), and republishes `docs/data.json`—even when your computer is off.

---

## Deploy Your Own Instance (Free on GitHub)

1. **Fork or clone** this repository to your GitHub account (must be **Public** to use free GitHub Pages).
2. **Add a free Gemini API key** *(optional, enables automatic weekly video transcript distillation)*:
   - Get an API key from [Google AI Studio](https://aistudio.google.com/apikey).
   - Go to **Settings → Secrets and variables → Actions → New repository secret**.
   - Name: `GEMINI_API_KEY` · Value: your API key.
   - *(Repository secrets are encrypted by GitHub and never exposed on the public Pages site or in workflow logs.)*
3. **Enable GitHub Pages:**
   - Go to **Settings → Pages**.
   - Under **Build and deployment**, set **Source** to `Deploy from a branch`, **Branch** to `main`, and folder to `/docs`, then click **Save**.
   - Your dashboard will go live at `https://<your-username>.github.io/<your-repo>/`.
4. **Run a manual sync anytime:**
   - Open **Actions → AI Radar Weekly Sync → Run workflow** (scheduled runs also trigger automatically every Monday at 14:30 UTC / 8:00 PM IST).

---

## Local Preview & Manual Sync

```bash
# Preview the static site locally
python -m http.server 5050 --directory docs

# (Optional) Install dependencies and run a manual sync locally
pip install -r requirements.txt
python sync/run_sync.py --mode weekly
python sync/gemini_enrich.py   # requires GEMINI_API_KEY env var
python sync/export_site.py
```
