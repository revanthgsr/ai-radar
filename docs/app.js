const OVERRIDES_KEY = "ai-radar-overrides-v1";
const CUSTOM_ITEMS_KEY = "ai-radar-custom-items-v1";

const state = {
  staticData: null,
  view: "items", // items | explore | diff
  domain: "all",
  includeArchived: false,
  q: "",
  openSource: false,
  fits4gb: false,
  commercialOk: false,
  hasComfyui: false,
  hasGguf: false,
  hasVerdict: false,
  runTier: "",
  vramTier: "",
  status: "",
  sort: "updated",
  layout: "table", // table | cards
  stats: null,
  items: [],
  activeItem: null,
};

const $ = (id) => document.getElementById(id);

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function slugify(text) {
  return (
    String(text || "")
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/-+/g, "-")
      .replace(/^-|-$/g, "") || "item"
  );
}

function loadJsonStorage(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch {
    return fallback;
  }
}

function saveJsonStorage(key, val) {
  try {
    localStorage.setItem(key, JSON.stringify(val));
  } catch {
    // ignore quota errors
  }
}

function getMergedItems() {
  const base = state.staticData?.items || [];
  const custom = loadJsonStorage(CUSTOM_ITEMS_KEY, []);
  const overrides = loadJsonStorage(OVERRIDES_KEY, {});
  const labels = state.staticData?.stats?.domain_labels || {};

  const merged = [];
  const seen = new Set();
  for (const raw of [...custom, ...base]) {
    if (!raw || !raw.id || seen.has(raw.id)) continue;
    seen.add(raw.id);
    const ov = overrides[raw.id] || {};
    const it = { ...raw, ...ov };
    it.domain_label = labels[it.domain] || it.domain_label || it.domain;
    merged.push(it);
  }
  return merged;
}

function computeStats() {
  const baseStats = state.staticData?.stats || {};
  const activeDomains = baseStats.active_domains || [];
  const archivedDomains = baseStats.archived_domains || [];
  const domainCounts = {};
  for (const d of [...activeDomains, ...archivedDomains]) domainCounts[d] = 0;

  const statusCounts = { inbox: 0, explore_next: 0, trying: 0, using: 0, skipped: 0 };
  const activeSet = new Set(activeDomains);
  let activeTotal = 0;
  let openSourceActive = 0;
  let verdictActive = 0;

  for (const it of getMergedItems()) {
    domainCounts[it.domain] = (domainCounts[it.domain] || 0) + 1;
    statusCounts[it.user_status] = (statusCounts[it.user_status] || 0) + 1;
    if (activeSet.has(it.domain)) {
      activeTotal += 1;
      if (it.is_open_source) openSourceActive += 1;
      if (it.verdict) verdictActive += 1;
    }
  }

  return {
    ...baseStats,
    active_total: activeTotal,
    open_source_active: openSourceActive,
    verdict_active: verdictActive,
    domain_counts: domainCounts,
    status_counts: statusCounts,
  };
}

function filterItems() {
  const activeSet = new Set(state.staticData?.stats?.active_domains || []);
  const q = state.q.trim().toLowerCase();
  const targetStatus = state.view === "explore" ? "explore_next" : state.status;

  const list = getMergedItems().filter((it) => {
    if (state.domain && state.domain !== "all") {
      if (it.domain !== state.domain) return false;
    } else if (!state.includeArchived && !activeSet.has(it.domain)) {
      return false;
    }
    if (q) {
      const hay = `${it.name} ${it.creator} ${it.sub_category} ${it.summary} ${it.verdict} ${it.where_to_run_notes}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    if (state.openSource && !it.is_open_source) return false;
    if (state.fits4gb && !["CPU-only", "<= 4GB"].includes(it.vram_tier)) return false;
    if (state.commercialOk && it.commercial_ok !== "Yes") return false;
    if (state.hasComfyui && !it.comfyui_workflow_url && !JSON.stringify(it.extra_links || []).toLowerCase().includes("comfyui")) return false;
    if (state.hasGguf && !it.gguf_url && !JSON.stringify(it.extra_links || []).toLowerCase().includes("gguf")) return false;
    if (state.hasVerdict && !it.verdict) return false;
    if (state.runTier && !(it.run_tiers || []).some((t) => t.includes(state.runTier))) return false;
    if (state.vramTier && it.vram_tier !== state.vramTier) return false;
    if (targetStatus && it.user_status !== targetStatus) return false;
    return true;
  });

  const pinSort = (a, b) => (b.is_pinned ? 1 : 0) - (a.is_pinned ? 1 : 0);
  list.sort((a, b) => {
    const p = pinSort(a, b);
    if (p !== 0) return p;
    if (state.sort === "score") {
      const sa = a.leaderboard_score ?? -1;
      const sb = b.leaderboard_score ?? -1;
      if (sb !== sa) return sb - sa;
      return a.name.localeCompare(b.name);
    }
    if (state.sort === "rank") {
      const ra = a.leaderboard_rank ?? 999999;
      const rb = b.leaderboard_rank ?? 999999;
      if (ra !== rb) return ra - rb;
      return a.name.localeCompare(b.name);
    }
    if (state.sort === "name") return a.name.localeCompare(b.name);
    const da = a.release_date || (a.last_updated_at || "").slice(0, 10);
    const db = b.release_date || (b.last_updated_at || "").slice(0, 10);
    if (db !== da) return db.localeCompare(da);
    return (b.last_updated_at || "").localeCompare(a.last_updated_at || "");
  });
  return list;
}

function itemToMarkdown(item) {
  const tags = [
    `ai-radar/${item.domain}`,
    item.is_open_source ? "open-source" : "proprietary",
  ];
  if (item.user_status && item.user_status !== "inbox") tags.push(`status/${item.user_status}`);
  const lines = [
    "---",
    `title: "${String(item.name || "").replace(/"/g, "")}"`,
    `creator: "${String(item.creator || "").replace(/"/g, "")}"`,
    `domain: "${item.domain}"`,
    `sub_category: "${item.sub_category || ""}"`,
    `open_source: ${Boolean(item.is_open_source)}`,
    `license: "${item.license || ""}"`,
    `commercial_ok: "${item.commercial_ok || ""}"`,
    `vram_tier: "${item.vram_tier || ""}"`,
    `status: "${item.user_status || "inbox"}"`,
    `release_date: "${item.release_date || ""}"`,
    `tags: [${tags.join(", ")}]`,
    "---",
    "",
    `# ${item.name}`,
  ];
  if (item.creator) lines.push(`**Creator:** ${item.creator}  `);
  lines.push(`**Domain:** ${item.domain_label || item.domain} (${item.sub_category || "General"})  `);
  if (item.leaderboard_score != null) {
    lines.push(`**ai-search.io Rank:** #${item.leaderboard_rank || "?"} (Score: ${item.leaderboard_score}, ${item.leaderboard_category || ""})  `);
  }
  lines.push("");
  if (item.summary) lines.push("## Summary", item.summary, "");
  if (item.verdict) lines.push("## AI Search Verdict", item.verdict, "");
  if (item.pros?.length) lines.push("## Pros", ...item.pros.map((p) => `- ${p}`), "");
  if (item.cons?.length) lines.push("## Cons / Gotchas", ...item.cons.map((c) => `- ${c}`), "");
  lines.push("## Where to Run It");
  if (item.run_tiers?.length) lines.push(`- **Tiers:** ${item.run_tiers.join(", ")}`);
  lines.push(`- **VRAM / Hardware:** ${item.vram_tier || "Unknown"}`);
  lines.push(`- **Commercial Use:** ${item.commercial_ok || "Check License"} (${item.license || "unspecified"})`);
  if (item.where_to_run_notes) lines.push(`- **Notes:** ${item.where_to_run_notes}`);
  lines.push("");
  const linkPairs = [
    ["Official Site", item.official_url],
    ["GitHub", item.github_url],
    ["Hugging Face", item.huggingface_url],
    ["ComfyUI Workflow", item.comfyui_workflow_url],
    ["GGUF Quant", item.gguf_url],
    ["Paper / arXiv", item.paper_url],
    ["ai-search.io", item.ai_search_io_url],
  ].filter(([, u]) => !!u);
  for (const ex of item.extra_links || []) {
    if (ex?.url) linkPairs.push([ex.label || ex.type || "Link", ex.url]);
  }
  if (linkPairs.length) {
    lines.push("## Links", ...linkPairs.map(([l, u]) => `- [${l}](${u})`), "");
  }
  if (item.source_videos?.length) {
    lines.push("## Source Videos (@theAIsearch)");
    for (const sv of item.source_videos) {
      if (sv?.url) lines.push(`- [${sv.title || sv.video_id}](${sv.url}) (${sv.published_at || ""})`);
    }
    lines.push("");
  }
  if (item.user_notes) lines.push("## My Notes", item.user_notes, "");
  return lines.join("\n").trim() + "\n";
}

function downloadMarkdown(filename, content) {
  const blob = new Blob([content], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function loadStats() {
  const stats = computeStats();
  state.stats = stats;

  $("count-all").textContent = stats.active_total;
  $("count-explore").textContent = stats.status_counts.explore_next || 0;

  const domNav = $("domain-nav");
  domNav.innerHTML = stats.active_domains
    .map((d) => {
      const active = state.view === "items" && state.domain === d ? "active" : "";
      const cnt = stats.domain_counts[d] || 0;
      return `<button class="nav-btn ${active}" data-view="items" data-domain="${d}">
        <span>${esc(stats.domain_labels[d] || d)}</span>
        <span class="badge-count">${cnt}</span>
      </button>`;
    })
    .join("");

  const archNav = $("archived-nav");
  archNav.innerHTML = stats.archived_domains
    .map((d) => {
      const active = state.view === "items" && state.domain === d ? "active" : "";
      const cnt = stats.domain_counts[d] || 0;
      return `<button class="nav-btn ${active}" data-view="items" data-domain="${d}">
        <span>${esc(stats.domain_labels[d] || d)}</span>
        <span class="badge-count">${cnt}</span>
      </button>`;
    })
    .join("");

  $("stats-pills").innerHTML = `
    <span class="stat-pill">${stats.active_total} Items</span>
    <span class="stat-pill">${stats.open_source_active} Open Source</span>
    <span class="stat-pill">${stats.verdict_active} With Verdicts</span>
    <span class="stat-pill">${stats.videos_total} Videos Indexed</span>
    <span class="stat-pill">Hosted Mode (Notes saved locally)</span>
  `;

  if (stats.last_sync) {
    const dt = (stats.last_sync.completed_at || stats.last_sync.started_at || "").slice(0, 16).replace("T", " ");
    $("last-sync-label").textContent = `Last sync: ${dt} UTC (${stats.last_sync.mode})`;
  }

  $("pending-banner").classList.add("hidden");
  $("btn-sync").textContent = "Cloud Synced";
  $("btn-sync").title = "Synced automatically every Monday by GitHub Actions";

  bindNavButtons();
}

function bindNavButtons() {
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.onclick = () => {
      const view = btn.dataset.view;
      const domain = btn.dataset.domain || "all";
      state.view = view;
      if (view === "items") state.domain = domain;
      if (view === "explore") state.domain = "all";
      updateActiveNavUI();
      refreshView();
    };
  });
}

function updateActiveNavUI() {
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    const match =
      btn.dataset.view === state.view &&
      (state.view !== "items" || btn.dataset.domain === state.domain);
    btn.classList.toggle("active", match);
  });

  if (state.view === "diff") {
    $("view-title").textContent = "What Changed This Week";
    $("filter-bar").classList.add("hidden");
    $("items-container").classList.add("hidden");
    $("diff-container").classList.remove("hidden");
  } else {
    $("filter-bar").classList.remove("hidden");
    $("items-container").classList.remove("hidden");
    $("diff-container").classList.add("hidden");
    if (state.view === "explore") {
      $("view-title").textContent = "Explore Next Queue";
    } else if (state.domain === "all") {
      $("view-title").textContent = "All Active Domains";
    } else {
      $("view-title").textContent = (state.stats?.domain_labels?.[state.domain]) || state.domain;
    }
  }
}

function renderLinks(item) {
  const links = [];
  if (item.github_url) links.push(["GitHub", item.github_url]);
  if (item.huggingface_url) links.push(["HF", item.huggingface_url]);
  if (item.comfyui_workflow_url) links.push(["ComfyUI", item.comfyui_workflow_url]);
  if (item.gguf_url) links.push(["GGUF", item.gguf_url]);
  if (item.paper_url) links.push(["Paper", item.paper_url]);
  if (item.official_url) links.push(["Site", item.official_url]);
  if (item.source_videos?.length) links.push(["Video", item.source_videos[0].url]);
  return links
    .slice(0, 4)
    .map(
      ([lbl, url]) =>
        `<a class="link-tag" href="${esc(url)}" target="_blank" rel="noopener" onclick="event.stopPropagation()">${esc(lbl)}</a>`
    )
    .join("");
}

function renderItems() {
  const box = $("items-container");
  if (!state.items.length) {
    box.innerHTML = `<div class="empty-state">No items match the current filters. Try clearing a filter or adding a custom tool.</div>`;
    return;
  }

  if (state.layout === "cards") {
    box.innerHTML = `<div class="cards-grid">${state.items
      .map((it) => {
        const osBadge = it.is_open_source
          ? `<span class="pill pill-open">Open Source</span>`
          : `<span class="pill pill-prop">Proprietary</span>`;
        const scoreBadge =
          it.leaderboard_score != null
            ? `<span class="pill pill-score">#${it.leaderboard_rank || "?"} · ${it.leaderboard_score}</span>`
            : "";
        const statusBadge =
          it.user_status && it.user_status !== "inbox"
            ? `<span class="pill pill-status">${esc(it.user_status.replace("_", " "))}</span>`
            : "";
        return `<article class="card" data-id="${esc(it.id)}">
          <div class="card-head">
            <div>
              <div class="item-title">${it.is_pinned ? "★ " : ""}${esc(it.name)}</div>
              <div class="item-sub">${esc(it.creator || it.domain_label)} · ${esc(it.sub_category || it.domain)}</div>
            </div>
            ${scoreBadge}
          </div>
          <div class="card-badges">
            ${osBadge}
            <span class="pill pill-prop">${esc(it.vram_tier)}</span>
            ${it.commercial_ok === "Yes" ? `<span class="pill pill-open">Commercial OK</span>` : ""}
            ${statusBadge}
          </div>
          <div class="card-summary">${esc(it.verdict || it.summary || "No summary yet.")}</div>
          <div class="quick-links">${renderLinks(it)}</div>
        </article>`;
      })
      .join("")}</div>`;
  } else {
    box.innerHTML = `<div class="table-wrap"><table class="radar-table">
      <thead>
        <tr>
          <th>Model / Tool</th>
          <th>Domain</th>
          <th>Open / License</th>
          <th>Where to Run</th>
          <th>Score</th>
          <th>AI Search Verdict / Summary</th>
          <th>Links</th>
        </tr>
      </thead>
      <tbody>
        ${state.items
          .map((it) => {
            const osBadge = it.is_open_source
              ? `<span class="pill pill-open">Open</span>`
              : `<span class="pill pill-prop">Closed</span>`;
            const commBadge =
              it.commercial_ok === "Yes"
                ? `<span class="pill pill-open">Comm: Yes</span>`
                : `<span class="pill pill-prop">${esc(it.commercial_ok)}</span>`;
            const runText = (it.run_tiers || []).slice(0, 2).join(", ") || "—";
            const scoreBadge =
              it.leaderboard_score != null
                ? `<span class="pill pill-score">#${it.leaderboard_rank || "?"} (${it.leaderboard_score})</span>`
                : "—";
            const statusTag =
              it.user_status && it.user_status !== "inbox"
                ? ` <span class="pill pill-status">${esc(it.user_status.replace("_", " "))}</span>`
                : "";
            return `<tr data-id="${esc(it.id)}">
              <td>
                <div class="item-title">${it.is_pinned ? "★ " : ""}${esc(it.name)}${statusTag}</div>
                <div class="item-sub">${esc(it.creator || "—")} · ${esc(it.release_date || "")}</div>
              </td>
              <td>
                <div>${esc(it.domain_label)}</div>
                <div class="item-sub">${esc(it.sub_category || "")}</div>
              </td>
              <td>
                <div>${osBadge} ${commBadge}</div>
                <div class="item-sub">${esc(it.license || "")}</div>
              </td>
              <td>
                <div><span class="pill pill-prop">${esc(it.vram_tier)}</span></div>
                <div class="item-sub">${esc(runText)}</div>
              </td>
              <td>${scoreBadge}</td>
              <td><div class="verdict-snippet">${esc(it.verdict || it.summary || "—")}</div></td>
              <td><div class="quick-links">${renderLinks(it)}</div></td>
            </tr>`;
          })
          .join("")}
      </tbody>
    </table></div>`;
  }

  box.querySelectorAll("[data-id]").forEach((el) => {
    el.onclick = () => openDrawer(el.dataset.id);
  });
}

function loadDiff() {
  const runs = state.staticData?.runs || [];
  const box = $("diff-container");
  if (!runs.length) {
    box.innerHTML = `<div class="empty-state">No sync runs recorded yet.</div>`;
    return;
  }
  box.innerHTML = runs
    .map((r) => {
      const diffs = r.diffs || [];
      const diffHtml = diffs.length
        ? `<ul class="diff-list">${diffs
            .slice(0, 40)
            .map(
              (d) =>
                `<li><span class="pill pill-score">${esc(d.change)}</span> <strong>${esc(d.name)}</strong> <span class="item-sub">[${esc(d.domain)}] ${esc(d.detail || "")}</span></li>`
            )
            .join("")}</ul>`
        : `<div class="item-sub">No item-level changes in this run.</div>`;
      return `<div class="diff-run">
        <div class="diff-run-head">
          <strong>Run #${r.id} · ${esc(r.mode)}</strong>
          <span class="item-sub">${esc((r.completed_at || r.started_at || "").slice(0, 19).replace("T", " "))} UTC · +${r.items_added} added, ${r.items_updated} updated, ${r.videos_processed} videos</span>
        </div>
        ${diffHtml}
      </div>`;
    })
    .join("");
}

function refreshView() {
  if (state.view === "diff") {
    loadDiff();
  } else {
    state.items = filterItems();
    renderItems();
  }
}

function patchItem(itemId, patch) {
  const overrides = loadJsonStorage(OVERRIDES_KEY, {});
  overrides[itemId] = { ...(overrides[itemId] || {}), ...patch };
  saveJsonStorage(OVERRIDES_KEY, overrides);
}

function openDrawer(itemId) {
  const item = getMergedItems().find((x) => x.id === itemId);
  if (!item) return;
  state.activeItem = item;
  $("drawer-kicker").textContent = `${item.domain_label} · ${item.sub_category || "General"}`;
  $("drawer-title").textContent = item.name;

  const links = [
    ["Official Site", item.official_url],
    ["GitHub", item.github_url],
    ["Hugging Face", item.huggingface_url],
    ["ComfyUI Workflow", item.comfyui_workflow_url],
    ["GGUF Quants", item.gguf_url],
    ["Paper / arXiv", item.paper_url],
    ["ai-search.io", item.ai_search_io_url],
  ].filter(([, u]) => !!u);
  for (const ex of item.extra_links || []) {
    if (ex?.url) links.push([ex.label || ex.type || "Link", ex.url]);
  }

  const videosHtml = (item.source_videos || []).length
    ? `<ul>${item.source_videos
        .map(
          (v) =>
            `<li><a href="${esc(v.url)}" target="_blank" rel="noopener">${esc(v.title || v.video_id)}</a> <span class="item-sub">(${esc(v.published_at || "")})</span></li>`
        )
        .join("")}</ul>`
    : `<div class="item-sub">No linked YouTube episode yet.</div>`;

  const statuses = [
    ["inbox", "Inbox"],
    ["explore_next", "Explore Next"],
    ["trying", "Trying"],
    ["using", "Using"],
    ["skipped", "Skip"],
  ];

  $("drawer-body").innerHTML = `
    <div class="card-badges">
      <span class="pill ${item.is_open_source ? "pill-open" : "pill-prop"}">${item.is_open_source ? "Open Source" : "Proprietary"}</span>
      <span class="pill pill-prop">Commercial: ${esc(item.commercial_ok)}</span>
      ${item.license ? `<span class="pill pill-prop">${esc(item.license)}</span>` : ""}
      ${item.leaderboard_score != null ? `<span class="pill pill-score">ai-search.io #${item.leaderboard_rank || "?"} · ${item.leaderboard_score}</span>` : ""}
    </div>

    <div class="drawer-box">
      <h4>Your Tracking Status</h4>
      <div class="status-row">
        ${statuses
          .map(
            ([val, lbl]) =>
              `<button class="status-btn ${item.user_status === val ? "active" : ""}" data-status="${val}">${lbl}</button>`
          )
          .join("")}
        <button class="status-btn ${item.is_pinned ? "active" : ""}" id="drawer-pin-btn">${item.is_pinned ? "★ Pinned" : "☆ Pin"}</button>
      </div>
    </div>

    ${item.verdict ? `<div class="drawer-box"><h4>AI Search Verdict</h4><div>${esc(item.verdict)}</div></div>` : ""}
    ${item.summary ? `<div class="drawer-box"><h4>Summary</h4><div>${esc(item.summary)}</div></div>` : ""}

    ${
      item.pros?.length || item.cons?.length
        ? `<div class="drawer-box">
            <h4>Pros &amp; Cons / Gotchas</h4>
            ${item.pros?.length ? `<strong>Pros</strong><ul>${item.pros.map((p) => `<li>${esc(p)}</li>`).join("")}</ul>` : ""}
            ${item.cons?.length ? `<strong style="display:block;margin-top:8px;">Cons / Gotchas</strong><ul>${item.cons.map((c) => `<li>${esc(c)}</li>`).join("")}</ul>` : ""}
          </div>`
        : ""
    }

    <div class="drawer-box">
      <h4>Where to Run It</h4>
      <div><strong>VRAM / Hardware:</strong> ${esc(item.vram_tier)}</div>
      <div><strong>Recommended Tiers:</strong> ${esc((item.run_tiers || []).join(" · ") || "Unspecified")}</div>
      ${item.where_to_run_notes ? `<div style="margin-top:6px;">${esc(item.where_to_run_notes)}</div>` : ""}
    </div>

    <div class="drawer-box">
      <h4>Direct Links</h4>
      <div class="quick-links">
        ${links.length ? links.map(([l, u]) => `<a class="link-tag" href="${esc(u)}" target="_blank" rel="noopener">${esc(l)}</a>`).join("") : "<span class='item-sub'>None recorded</span>"}
      </div>
    </div>

    <div class="drawer-box">
      <h4>Source Videos (@theAIsearch)</h4>
      ${videosHtml}
    </div>

    <div class="drawer-box">
      <h4>Personal Notes &amp; Project Ideas</h4>
      <textarea class="notes-area" id="drawer-notes" placeholder="Write project ideas, commands, or test results...">${esc(item.user_notes || "")}</textarea>
      <div style="display:flex;justify-content:space-between;align-items:center;margin-top:8px;">
        <span class="item-sub" id="notes-save-hint">Auto-saves on blur (in this browser)</span>
        <button type="button" class="btn btn-secondary" id="drawer-export-md">Export Obsidian .md</button>
      </div>
    </div>
  `;

  $("drawer-backdrop").classList.remove("hidden");
  $("detail-drawer").classList.remove("hidden");
  $("detail-drawer").setAttribute("aria-hidden", "false");

  $("drawer-body").querySelectorAll(".status-btn[data-status]").forEach((btn) => {
    btn.onclick = () => {
      patchItem(item.id, { user_status: btn.dataset.status });
      openDrawer(item.id);
      loadStats();
      refreshView();
    };
  });

  $("drawer-pin-btn").onclick = () => {
    patchItem(item.id, { is_pinned: !item.is_pinned });
    openDrawer(item.id);
    refreshView();
  };

  $("drawer-notes").onblur = (e) => {
    patchItem(item.id, { user_notes: e.target.value });
    $("notes-save-hint").textContent = "Saved in browser";
  };

  $("drawer-export-md").onclick = () => {
    downloadMarkdown(`${item.id}.md`, itemToMarkdown(item));
  };
}

function closeDrawer() {
  $("drawer-backdrop").classList.add("hidden");
  $("detail-drawer").classList.add("hidden");
  $("detail-drawer").setAttribute("aria-hidden", "true");
  state.activeItem = null;
}

function initListeners() {
  $("drawer-close").onclick = closeDrawer;
  $("drawer-backdrop").onclick = closeDrawer;

  $("btn-theme").onclick = () => {
    const html = document.documentElement;
    const next = html.getAttribute("data-theme") === "dark" ? "light" : "dark";
    html.setAttribute("data-theme", next);
    localStorage.setItem("ai-radar-theme", next);
  };
  const savedTheme = localStorage.getItem("ai-radar-theme");
  if (savedTheme) document.documentElement.setAttribute("data-theme", savedTheme);

  $("toggle-archived").onchange = (e) => {
    state.includeArchived = e.target.checked;
    $("archived-nav").classList.toggle("hidden", !state.includeArchived);
    if (!state.includeArchived && ["speech", "3d"].includes(state.domain)) {
      state.domain = "all";
      updateActiveNavUI();
    }
    refreshView();
  };

  let qTimer = null;
  $("filter-q").oninput = (e) => {
    clearTimeout(qTimer);
    qTimer = setTimeout(() => {
      state.q = e.target.value;
      refreshView();
    }, 200);
  };

  const chipBind = (id, key) => {
    $(id).onclick = () => {
      state[key] = !state[key];
      $(id).classList.toggle("active", state[key]);
      refreshView();
    };
  };
  chipBind("chip-4gb", "fits4gb");
  chipBind("chip-open", "openSource");
  chipBind("chip-commercial", "commercialOk");
  chipBind("chip-comfy", "hasComfyui");
  chipBind("chip-gguf", "hasGguf");
  chipBind("chip-verdict", "hasVerdict");

  $("filter-run-tier").onchange = (e) => { state.runTier = e.target.value; refreshView(); };
  $("filter-vram").onchange = (e) => { state.vramTier = e.target.value; refreshView(); };
  $("filter-status").onchange = (e) => { state.status = e.target.value; refreshView(); };
  $("filter-sort").onchange = (e) => { state.sort = e.target.value; refreshView(); };

  $("view-table-btn").onclick = () => {
    state.layout = "table";
    $("view-table-btn").classList.add("active");
    $("view-cards-btn").classList.remove("active");
    renderItems();
  };
  $("view-cards-btn").onclick = () => {
    state.layout = "cards";
    $("view-cards-btn").classList.add("active");
    $("view-table-btn").classList.remove("active");
    renderItems();
  };

  $("btn-sync").onclick = () => {
    alert(
      "Hosted Mode: This site updates automatically every Monday via GitHub Actions.\n\nTo trigger an update immediately, open your GitHub repository → Actions → 'AI Radar Weekly Sync' → Run workflow."
    );
  };

  $("btn-export-view").onclick = () => {
    const label = state.domain !== "all" ? state.domain : (state.view === "explore" ? "explore-next" : "all");
    const header = [`# AI Radar Export — ${label}`, `_Items: ${state.items.length}_`, "", "---", ""].join("\n");
    const content = header + state.items.map(itemToMarkdown).join("\n---\n\n");
    downloadMarkdown(`ai-radar-${slugify(label)}.md`, content);
  };

  // Add Tool Modal
  const closeAdd = () => $("add-modal-backdrop").classList.add("hidden");
  $("btn-add-item").onclick = () => $("add-modal-backdrop").classList.remove("hidden");
  $("add-modal-close").onclick = closeAdd;
  $("add-modal-cancel").onclick = closeAdd;
  $("add-item-form").onsubmit = (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const payload = {
      name: fd.get("name"),
      creator: fd.get("creator"),
      domain: fd.get("domain"),
      sub_category: fd.get("sub_category"),
      license: fd.get("license"),
      commercial_ok: fd.get("commercial_ok"),
      vram_tier: fd.get("vram_tier"),
      user_status: fd.get("user_status"),
      is_open_source: fd.get("is_open_source") === "on",
      github_url: fd.get("github_url"),
      summary: fd.get("summary"),
      where_to_run_notes: fd.get("where_to_run_notes"),
    };
    const custom = loadJsonStorage(CUSTOM_ITEMS_KEY, []);
    const today = new Date().toISOString().slice(0, 10);
    custom.unshift({
      id: slugify(payload.name),
      ...payload,
      run_tiers: payload.vram_tier === "CPU-only" ? ["Laptop / Cheap CPU VPS"] : ["Free Cloud GPU / Free API"],
      pros: [],
      cons: [],
      extra_links: [],
      source_videos: [],
      release_date: today,
      last_updated_at: new Date().toISOString(),
      source_flags: "curated",
      is_pinned: false,
      user_notes: "",
    });
    saveJsonStorage(CUSTOM_ITEMS_KEY, custom);
    e.target.reset();
    closeAdd();
    loadStats();
    refreshView();
  };
}

async function boot() {
  initListeners();
  const res = await fetch("./data.json");
  if (!res.ok) throw new Error("Failed to load data.json");
  state.staticData = await res.json();
  loadStats();
  updateActiveNavUI();
  refreshView();
}

boot();
