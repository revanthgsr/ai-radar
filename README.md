# AI Radar

Domain-first AI tracker merging **ai-search.io** leaderboards, directory, and papers with **@theAIsearch** (`UCIgnGlGkVRhd4qNFcEwLL4A`) YouTube video links, ComfyUI/GGUF resources, and transcript verdicts.

Hosted **24/7 on GitHub Pages** and kept up to date automatically by **GitHub Actions** every week (even when your laptop is off).

---

## 24/7 Cloud Hosting Setup (GitHub Pages + GitHub Actions)

1. **Create a new GitHub repository** (choose **Public** if you're on a free GitHub plan so GitHub Pages hosting is enabled).
2. **Push this `ai-radar` folder to GitHub:**
   ```powershell
   cd "d:\Projects\openSource AI\ai-radar"
   git remote add origin https://github.com/<YOUR_USERNAME>/<YOUR_REPO>.git
   git push -u origin main
   ```
3. **Add your free Gemini API key for weekly video distillation:**
   - Create a free API key at [Google AI Studio](https://aistudio.google.com/apikey).
   - In your GitHub repo: **Settings → Secrets and variables → Actions → New repository secret**
   - Name: `GEMINI_API_KEY` · Value: `<your key>`
   - **Security note:** GitHub encrypts repository secrets—your API key is never committed to files, never accessible from the public GitHub Pages site, and automatically masked (`***`) in workflow logs.
4. **Enable GitHub Pages:**
   - In your GitHub repo: **Settings → Pages**
   - Under **Build and deployment**, set **Source** to `Deploy from a branch`, **Branch** to `main`, and folder to `/docs`, then click **Save**.
   - Your live site will be available at `https://<YOUR_USERNAME>.github.io/<YOUR_REPO>/`.
5. **Run a manual sync anytime:**
   - Go to **Actions → AI Radar Weekly Sync → Run workflow** (otherwise it runs automatically every **Monday at 8:00 PM IST**).

---

## Optional Offline Preview

If you ever want to preview `docs/` locally without Flask:

```powershell
python -m http.server 5050 --directory "d:\Projects\openSource AI\ai-radar\docs"
```

Then open [http://127.0.0.1:5050](http://127.0.0.1:5050).
