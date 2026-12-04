(() => {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

  const POSITIONS = ["ALL", "PG", "SG", "G", "SF", "PF", "F", "C", "U"];
  const TEAM_SHORT = {
    "Team iamgm": "iamgm",
    "Lock又串唔lock又串 DLLM": "Lock又串…",
    "WhyKTcantwinwithJokic": "WhyKT…",
    "SkyTree1202": "SkyTree",
    "TeamTitan": "TeamTitan",
    "pokerkt": "pokerkt",
  };

  const state = {
    meta: null,
    players: [],
    dailyWatch: null,
    search: "",
    ownership: "ALL",
    position: "ALL",
    sortKey: "hit30",
    sortDir: "desc",
    hideSmall: false,
    hideInjured: false,
    minAvgMin: 0,
    minGp: 0,
    expandedId: null,
  };

  let searchTimer = null;
  let toastTimer = null;

  /* ------------------------------------------------------------------ utils */
  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function escapeAttr(value) {
    return escapeHtml(value);
  }

  function normalizeText(value) {
    return String(value ?? "")
      .normalize("NFKD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase();
  }

  function fmtNum(value, digits = 1) {
    return value === null || value === undefined || Number.isNaN(Number(value))
      ? "—"
      : Number(value).toFixed(digits);
  }

  function fmtPct(value, digits = 1) {
    return value === null || value === undefined || Number.isNaN(Number(value))
      ? "—"
      : `${(Number(value) * 100).toFixed(digits)}%`;
  }

  function pctWidth(value) {
    if (value === null || value === undefined) return 0;
    return Math.max(0, Math.min(100, Number(value) * 100));
  }

  function formatDate(value) {
    if (!value || value.length < 10) return "—";
    return `${value.slice(5, 7)}/${value.slice(8, 10)}`;
  }

  function shortTeamName(name) {
    if (!name) return "FA";
    if (TEAM_SHORT[name]) return TEAM_SHORT[name];
    return name.length > 15 ? `${name.slice(0, 14)}…` : name;
  }

  function teamColor(teamId) {
    return teamId ? `var(--team-${teamId})` : "var(--muted-2)";
  }

  function initials(name) {
    const parts = String(name || "?").trim().split(/\s+/);
    return parts.slice(0, 2).map((part) => part[0] || "").join("").toUpperCase() || "?";
  }

  function toast(message) {
    const el = $("#toast");
    if (!el) return;
    el.textContent = message;
    el.classList.add("is-visible");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("is-visible"), 2200);
  }

  /* ------------------------------------------------------------------- data */
  async function fetchJson(path) {
    const response = await fetch(path, { cache: "no-store" });
    if (!response.ok) throw new Error(`${path} HTTP ${response.status}`);
    return response.json();
  }

  async function init() {
    bindEvents();
    try {
      const [meta, payload, dailyWatch] = await Promise.all([
        fetchJson("data/meta.json"),
        fetchJson("data/players.json"),
        fetchJson("data/daily_watch.json").catch(() => ({ players: [], latest_game_date: null })),
      ]);
      state.meta = meta;
      state.players = Array.isArray(payload.players) ? payload.players : [];
      state.dailyWatch = dailyWatch;
      if (!state.players.length) throw new Error("players.json 沒有球員資料");
      renderHeader();
      renderDailyWatch();
      renderAll();
    } catch (error) {
      console.error(error);
      renderLoadError(error);
    }
  }

  function renderLoadError(error) {
    const tbody = $("#players-body");
    if (tbody) {
      tbody.innerHTML = `
        <tr class="empty-row"><td colspan="16">
          <div class="empty-state">
            <div class="empty-icon">!</div>
            <strong>資料載入失敗</strong>
            <p>請確認 <code>data/players.json</code> 存在，並以 HTTP 伺服器開啟：<br>
            <code>python -m http.server 8000</code>，再瀏覽 <code>http://localhost:8000</code>。</p>
            <p class="muted">${escapeHtml(error.message || error)}</p>
          </div>
        </td></tr>`;
    }
    const freshness = $("#freshness-text");
    if (freshness) freshness.textContent = "資料未載入";
  }

  /* ----------------------------------------------------------------- header */
  function renderHeader() {
    const meta = state.meta;
    const league = meta.league || {};
    const counts = meta.counts || {};
    const latest = meta.latest_game_date ? formatDate(meta.latest_game_date) : "—";
    const sampleLabel = $("#small-sample-label");
    if (sampleLabel) {
      const cutoff = meta.window?.small_sample_threshold;
      sampleLabel.textContent = cutoff === undefined ? "(動態門檻)" : `(GP < ${fmtNum(cutoff, 1)} 場)`;
    }

    $("#league-name").textContent = league.name || "NBA Lock-In";
    $("#league-tags").innerHTML = [
      `<span class="tag">Season ${escapeHtml(league.season || "—")}</span>`,
      `<span class="tag">Week ${escapeHtml(league.week || "—")}</span>`,
      `<span class="tag ${league.median ? "tag-accent" : ""}">Median ${league.median ? "ON" : "OFF"}</span>`,
    ].join("");

    $("#last-updated").textContent = meta.generated_at_hkt || "—";
    $("#latest-game").textContent = `最新賽事 ${latest}`;
    $("#league-id").textContent = league.id || "1417917808020361216";
    $("#cache-count").textContent = `${counts.games ?? 0} 場已快取`;

    const freshness = $("#freshness");
    const freshnessText = $("#freshness-text");
    const generated = Date.parse(meta.generated_at_utc || "");
    const ageHours = Number.isFinite(generated) ? (Date.now() - generated) / 3600000 : null;
    const stale = ageHours !== null && ageHours > 30;
    freshness.classList.toggle("is-stale", stale);
    freshnessText.textContent = stale ? "資料可能過期" : "資料已更新";
    freshness.title = ageHours === null ? "" : `資料產生時間距今約 ${ageHours.toFixed(1)} 小時`;

    const warnings = Array.isArray(meta.warnings) ? meta.warnings : [];
    const warningItem = $("#warning-item");
    if (warnings.length) {
      warningItem.hidden = false;
      $("#warning-text").textContent = warnings.length === 1
        ? warnings[0]
        : `${warnings[0]}（另有 ${warnings.length - 1} 項）`;
      warningItem.title = warnings.join("\n");
    } else {
      warningItem.hidden = true;
    }

    $("#kpi-players").textContent = counts.players ?? "—";
    $("#kpi-players-sub").textContent = `${league.teams ?? 6} 隊 · ${counts.rostered ?? "—"} 人名單`;
    $("#kpi-fa").textContent = counts.free_agents ?? "—";
    const mine = state.players.filter((p) => p.roster && p.roster.is_iamgm).length;
    $("#kpi-mine").textContent = mine || "—";
    $("#kpi-games").textContent = counts.games ?? "—";
    $("#kpi-games-sub").textContent = `最新賽事 ${latest} · 本季逐場`;
    $("#footer-updated").textContent = `更新 ${meta.generated_at_hkt || "—"}`;
  }

  function renderDailyWatch() {
    const data = state.dailyWatch || {};
    const entries = Array.isArray(data.players) ? data.players : [];
    const date = data.latest_game_date;
    const dateEl = $("#daily-watch-date");
    const countEl = $("#daily-watch-count");
    const content = $("#daily-watch-content");
    if (dateEl) dateEl.textContent = date ? formatDate(date) : "尚無賽事資料";
    if (countEl) countEl.textContent = `${entries.length} 人`;
    if (!content) return;
    if (!entries.length) {
      content.innerHTML = '<p class="watch-empty">最新比賽日沒有符合 30+ FP，或 FA / Waivers 24+ FP 的球員。</p>';
      return;
    }
    const rows = entries.map((player) => {
      const delta = player.min_delta;
      const deltaText = delta === null || delta === undefined
        ? "—"
        : `${Number(delta) > 0 ? "+" : ""}${fmtNum(delta, 1)}`;
      const deltaClass = delta > 0 ? "is-positive" : delta < 0 ? "is-negative" : "";
      return `<tr>
        <td class="watch-player">${escapeHtml(player.name)}</td>
        <td>${escapeHtml(player.team || "—")}</td>
        <td><span class="watch-type ${player.is_free_agent ? "is-fa" : ""}">${escapeHtml(player.watch_type || "—")}</span></td>
        <td class="num">${fmtNum(player.fp, 1)}</td>
        <td class="num">${fmtNum(player.min, 1)}</td>
        <td class="num ${deltaClass}">${deltaText}</td>
      </tr>`;
    }).join("");
    content.innerHTML = `<div class="watch-table-wrap"><table class="watch-table">
      <thead><tr><th>球員</th><th>NBA</th><th>達標類型</th><th>FP</th><th>MIN</th><th>MIN Δ vs L10</th></tr></thead>
      <tbody>${rows}</tbody>
    </table></div><p class="watch-note">MIN Δ = 最新賽事 MIN − 該球員近 10 場平均 MIN。日期：${escapeHtml(date || "—")}。</p>`;
  }

  /* ---------------------------------------------------------------- filters */
  function matchesOwnership(player) {
    const roster = player.roster || {};
    if (state.ownership === "ALL") return true;
    if (state.ownership === "FA") return Boolean(roster.is_free_agent);
    if (state.ownership === "MINE") return Boolean(roster.is_iamgm);
    if (state.ownership.startsWith("team:")) {
      return Number(roster.team_id) === Number(state.ownership.slice(5));
    }
    return true;
  }

  function matchesSearch(player) {
    const query = normalizeText(state.search).trim();
    if (!query) return true;
    const roster = player.roster || {};
    const haystack = normalizeText([
      player.name,
      player.team,
      player.team_name,
      player.position_label,
      roster.team_name,
      roster.owner,
      player.injury_status,
    ].join(" "));
    return query.split(/\s+/).every((token) => haystack.includes(token));
  }

  function matchesSmallSample(player) {
    return !state.hideSmall || !player.small_sample;
  }

  function matchesInjury(player) {
    return !state.hideInjured || !String(player.injury_status ?? "").trim();
  }

  function matchesMinAvgMin(player) {
    return state.minAvgMin <= 0 || (player.avg_min !== null && player.avg_min !== undefined
      && Number(player.avg_min) >= state.minAvgMin);
  }

  function matchesMinGp(player) {
    return state.minGp <= 0 || Number(player.gp || 0) >= state.minGp;
  }

  function filteredPlayers(ignorePosition = false) {
    return state.players.filter((player) => (
      matchesOwnership(player)
      && matchesSearch(player)
      && matchesSmallSample(player)
      && matchesInjury(player)
      && matchesMinAvgMin(player)
      && matchesMinGp(player)
      && (ignorePosition || state.position === "ALL" || (player.tabs || []).includes(state.position))
    ));
  }

  /* ------------------------------------------------------------------- sort */
  function sortValue(player, key) {
    switch (key) {
      case "rank": return player.rank;
      case "name": return player.name;
      case "gp": return player.gp;
      case "last14": return player.last14 ? player.last14.avg_fp : null;
      case "last7": return player.last7 ? player.last7.avg_fp : null;
      case "max": return player.max_fp;
      case "avg": return player.season_avg_fp;
      case "hit24": return player.hit24;
      case "hit30": return player.hit30;
      case "hit40": return player.hit40;
      case "prob30": return player.prob30;
      case "prob40": return player.prob40;
      case "fpmin": return player.fp_per_min_l10;
      case "min": return player.avg_min;
      case "usage": return player.usage_proxy;
      default: return null;
    }
  }

  function sortedPlayers(players) {
    const list = players.slice();
    list.sort((a, b) => {
      const av = sortValue(a, state.sortKey);
      const bv = sortValue(b, state.sortKey);
      if (av === null || av === undefined) {
        if (bv === null || bv === undefined) return String(a.name).localeCompare(String(b.name));
        return 1;
      }
      if (bv === null || bv === undefined) return -1;
      let cmp;
      if (typeof av === "string" || typeof bv === "string") {
        cmp = String(av).localeCompare(String(bv));
      } else {
        cmp = Number(av) - Number(bv);
      }
      if (cmp === 0) {
        const ar = Number(a.rank ?? 9999);
        const br = Number(b.rank ?? 9999);
        if (ar !== br) return ar - br;
        return String(a.name).localeCompare(String(b.name));
      }
      return state.sortDir === "asc" ? cmp : -cmp;
    });
    return list;
  }

  function setSort(key, toggleIfSame = false) {
    if (toggleIfSame && state.sortKey === key) {
      state.sortDir = state.sortDir === "asc" ? "desc" : "asc";
    } else {
      state.sortKey = key;
      state.sortDir = key === "name" || key === "rank" ? "asc" : "desc";
    }
    updateSortUI();
    renderTable();
  }

  function updateSortUI() {
    const select = $("#sort-select");
    if (select) {
      const exists = Array.from(select.options).some((option) => option.value === state.sortKey);
      if (exists) select.value = state.sortKey;
    }
    const dirButton = $("#sort-dir");
    if (dirButton) {
      dirButton.classList.toggle("is-asc", state.sortDir === "asc");
      dirButton.setAttribute("aria-label", state.sortDir === "asc" ? "目前升冪，點擊改為降冪" : "目前降冪，點擊改為升冪");
      dirButton.title = state.sortDir === "asc" ? "升冪" : "降冪";
    }
    $$("th[data-sort]").forEach((th) => {
      const key = th.dataset.sort;
      th.classList.toggle("sorted-asc", key === state.sortKey && state.sortDir === "asc");
      th.classList.toggle("sorted-desc", key === state.sortKey && state.sortDir === "desc");
      th.setAttribute("aria-sort", key === state.sortKey
        ? (state.sortDir === "asc" ? "ascending" : "descending")
        : "none");
    });
  }

  /* --------------------------------------------------------------- controls */
  function renderOwnershipChips() {
    const container = $("#ownership-chips");
    if (!container) return;
    const meta = state.meta || {};
    const teams = Array.isArray(meta.teams) ? meta.teams : [];
    const items = [
      { key: "ALL", label: "全部" },
      { key: "FA", label: "FA / WA" },
      { key: "MINE", label: "Team iamgm" },
    ];
    teams.filter((team) => !team.is_iamgm).forEach((team) => {
      items.push({
        key: `team:${team.id}`,
        label: shortTeamName(team.name),
        team,
      });
    });

    container.innerHTML = items.map((item) => {
      const active = state.ownership === item.key;
      const dot = item.team
        ? `<span class="team-dot" style="--team-color:${teamColor(item.team.id)}"></span>`
        : "";
      const title = item.team ? ` title="${escapeAttr(item.team.name)}"` : "";
      return `<button type="button" class="chip ${active ? "is-active" : ""}" data-ownership="${escapeAttr(item.key)}" aria-pressed="${active}"${title}>${dot}${escapeHtml(item.label)}</button>`;
    }).join("");
  }

  function renderPositionTabs() {
    const container = $("#position-tabs");
    if (!container) return;
    const base = filteredPlayers(true);
    container.innerHTML = POSITIONS.map((pos) => {
      const active = state.position === pos;
      const count = pos === "ALL"
        ? base.length
        : base.filter((player) => (player.tabs || []).includes(pos)).length;
      const label = pos === "ALL" ? "ALL" : pos;
      return `<button type="button" class="tab ${active ? "is-active" : ""}" data-pos="${pos}" role="tab" aria-selected="${active}" aria-pressed="${active}">${label}<span class="tab-count">${count}</span></button>`;
    }).join("");
  }

  function resetFilters() {
    state.search = "";
    state.ownership = "ALL";
    state.position = "ALL";
    state.hideSmall = false;
    state.hideInjured = false;
    state.minAvgMin = 0;
    state.minGp = 0;
    state.expandedId = null;
    const search = $("#search");
    if (search) search.value = "";
    const clear = $("#clear-search");
    if (clear) clear.hidden = true;
    const hide = $("#hide-small");
    if (hide) hide.checked = false;
    const hideInjured = $("#hide-injured");
    if (hideInjured) hideInjured.checked = false;
    const minAvgMin = $("#min-avg-min");
    if (minAvgMin) minAvgMin.value = "0";
    const minGp = $("#min-gp");
    if (minGp) minGp.value = "0";
    state.sortKey = "hit30";
    state.sortDir = "desc";
    updateSortUI();
    renderAll();
  }

  /* ---------------------------------------------------------------- render */
  function renderAll() {
    if (!state.meta) return;
    renderPositionTabs();
    renderOwnershipChips();
    renderTable();
    updateSortUI();
  }

  function renderTable() {
    const tbody = $("#players-body");
    if (!tbody) return;
    const useModal = isMobileView();
    const list = sortedPlayers(filteredPlayers());
    if (state.expandedId && !list.some((player) => player.id === state.expandedId)) {
      state.expandedId = null;
    }

    if (!list.length) {
      tbody.innerHTML = `
        <tr class="empty-row"><td colspan="16">
          <div class="empty-state">
            <div class="empty-icon">0</div>
            <strong>沒有符合條件的球員</strong>
            <p>試試調低 MIN／GP 門檻、清除搜尋，或重設篩選條件。</p>
            <button type="button" class="btn btn-primary" data-reset>重設篩選</button>
          </div>
        </td></tr>`;
    } else {
      tbody.innerHTML = list.map((player) => rowHtml(player, !useModal)).join("");
    }

    const expandedPlayer = state.expandedId
      ? list.find((player) => player.id === state.expandedId)
      : null;
    if (expandedPlayer && useModal) openDetailModal(expandedPlayer);
    else closeDetailModal();

    const countText = `${list.length} 名 / 共 ${state.players.length} 名`;
    const resultCount = $("#result-count");
    if (resultCount) resultCount.textContent = countText;
    const footCount = $("#table-foot-count");
    if (footCount) {
      const cutoff = state.players[0]?.small_sample_threshold;
      footCount.textContent = `顯示 ${countText}${state.hideSmall ? ` · 已隱藏 GP < ${fmtNum(cutoff, 1)} 小樣本` : ""}`;
    }
  }

  function rowHtml(player, includeDetail = true) {
    const expanded = state.expandedId === player.id;
    const showDetail = expanded && includeDetail;
    const roster = player.roster || {};
    const isFA = Boolean(roster.is_free_agent);
    const slot = roster.slot || (isFA ? "FA" : "BN");
    const slotLabel = slot === "UTIL" ? "U" : slot;
    const slotClass = roster.is_ir ? "slot-ir" : roster.is_starter ? "slot-starter" : "";
    const teamName = roster.team_name || (isFA ? "FA / Waivers" : "");
    const injury = player.injury_status
      ? `<span class="injury" title="${escapeAttr(player.injury_status)}">${escapeHtml(String(player.injury_status).slice(0, 6).toUpperCase())}</span>`
      : "";
    const last14 = player.last14 || {};
    const l14 = fmtNum(last14.avg_fp, 2);
    const l14Sub = `${last14.games ?? 0}G`;
    const hit24 = fmtPct(player.hit24);
    const hit30 = fmtPct(player.hit30);
    const hit40 = fmtPct(player.hit40);
    const prob30 = fmtPct(player.prob30);
    const prob40 = fmtPct(player.prob40);
    const rowClass = expanded ? "player-row is-expanded" : "player-row";

    return `
      <tr class="${rowClass}" data-player-id="${escapeAttr(player.id)}" tabindex="0" aria-expanded="${expanded}" aria-controls="detail-${escapeAttr(player.id)}">
        <td class="col-rank">${player.rank ?? "—"}</td>
        <td class="col-player">
          <div class="player-cell">
            <div class="avatar">
              <img src="${escapeAttr(player.headshot || "")}" alt="" loading="lazy" decoding="async" onerror="this.style.display='none';this.parentElement.classList.add('fallback')">
              <span>${escapeHtml(initials(player.name))}</span>
            </div>
            <div class="player-main">
              <div class="player-name">${escapeHtml(player.name)}${injury}</div>
              <div class="player-sub">
                <span class="team-abbr">${escapeHtml(player.team || "FA")}</span>
                <span class="pos-label">${escapeHtml(player.position_label || "—")}</span>
        ${player.small_sample ? `<span class="sample-badge" title="GP ${player.gp || 0}，低於動態樣本門檻 ${fmtNum(player.small_sample_threshold, 1)}">小樣本</span>` : ""}
                <span class="mobile-l14">L14 ${l14} · ${player.gp ?? 0}G</span>
              </div>
            </div>
          </div>
        </td>
        <td class="col-roster">
          <div class="roster-cell">
            <div class="roster-line">
              <span class="team-dot" style="background:${teamColor(roster.team_id)}"></span>
              <span class="roster-name ${isFA ? "is-fa" : ""}" title="${escapeAttr(teamName)}">${escapeHtml(isFA ? "FA / WA" : shortTeamName(teamName))}</span>
              <span class="slot ${slotClass}">${escapeHtml(slotLabel)}</span>
            </div>
            <span class="roster-note">${isFA ? "自由市場" : roster.is_ir ? "IR 名單" : roster.is_starter ? "先發" : "替補"}</span>
          </div>
        </td>
        <td class="col-gp"><span class="gp-value">${player.gp ?? 0}</span></td>
        <td class="col-l14"><span class="l14-value">${l14}</span><span class="cell-sub">${l14Sub}</span></td>
        <td class="col-max"><span class="max-value">${fmtNum(player.max_fp, 1)}</span></td>
        <td class="col-rate col-rate-24"><span class="rate rate-24" style="--pct:${pctWidth(player.hit24)}">${hit24}</span></td>
        <td class="col-rate col-rate-30 col-key"><span class="rate rate-30" style="--pct:${pctWidth(player.hit30)}">${hit30}</span></td>
        <td class="col-rate col-rate-40"><span class="rate rate-40" style="--pct:${pctWidth(player.hit40)}">${hit40}</span></td>
        <td class="col-prob col-key"><span class="prob">${prob30}</span></td>
        <td class="col-prob col-prob40"><span class="prob prob-40">${prob40}</span></td>
        <td class="col-fpmin"><span class="min-value">${fmtNum(player.fp_per_min_l10, 3)}</span></td>
        <td class="col-min"><span class="min-value">${fmtNum(player.avg_min, 1)}</span></td>
        <td class="col-usage"><span class="usage-value">${fmtNum(player.usage_proxy, 1)}</span></td>
        <td class="col-trend">${sparkline(player.trend)}</td>
        <td class="col-expand">
          <button type="button" class="expand-btn" data-expand="${escapeAttr(player.id)}" aria-label="展開 ${escapeAttr(player.name)} 的最近 10 場明細" aria-expanded="${expanded}" aria-controls="detail-${escapeAttr(player.id)}">
            <svg viewBox="0 0 12 12" aria-hidden="true"><path d="m2.5 4.5 3.5 3 3.5-3" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>
          </button>
        </td>
      </tr>
      ${showDetail ? detailRow(player) : ""}`;
  }

  function sparkline(values) {
    const vals = (Array.isArray(values) ? values : []).map(Number).filter(Number.isFinite);
    if (!vals.length) return '<span class="muted">—</span>';
    const w = 86;
    const h = 27;
    const pad = 3;
    const min = 0;
    const max = Math.max(45, ...vals);
    const x = (index) => pad + index * (w - pad * 2) / Math.max(1, vals.length - 1);
    const y = (value) => h - pad - ((value - min) / (max - min)) * (h - pad * 2);
    const points = vals.map((value, index) => `${x(index).toFixed(1)},${y(value).toFixed(1)}`).join(" ");
    const area = `${pad},${h - pad} ${points} ${w - pad},${h - pad}`;
    const refY = y(30).toFixed(1);
    const last = vals[vals.length - 1];
    return `<svg class="sparkline" viewBox="0 0 ${w} ${h}" role="img" aria-label="近 10 場 FP 趨勢">
      <line class="spark-ref" x1="${pad}" y1="${refY}" x2="${w - pad}" y2="${refY}"></line>
      <polygon class="spark-area" points="${area}"></polygon>
      <polyline class="spark-line" points="${points}"></polyline>
      <circle class="spark-dot ${last < 24 ? "is-cold" : ""}" cx="${x(vals.length - 1).toFixed(1)}" cy="${y(last).toFixed(1)}" r="2"></circle>
    </svg>`;
  }

  function summaryCard(label, value, sub, className = "") {
    return `<div class="summary-card">
      <span class="label">${escapeHtml(label)}</span>
      <span class="value ${className}">${value}</span>
      ${sub ? `<span class="sub">${escapeHtml(sub)}</span>` : ""}
    </div>`;
  }

  function bonusChips(game) {
    const bonus = game.bonus || {};
    const defs = [
      ["dd", "DD", ""],
      ["td", "TD", "td"],
      ["b40", "40+", "pts"],
      ["b50", "50+", "pts"],
      ["b15ast", "15AST", ""],
      ["b20reb", "20REB", ""],
    ];
    const chips = defs
      .filter(([key]) => Number(bonus[key] || 0) > 0)
      .map(([key, label, cls]) => `<span class="bonus-chip ${cls}">${label} +${fmtNum(bonus[key], 0)}</span>`);
    return chips.length ? chips.join("") : '<span class="muted">—</span>';
  }

  function detailRow(player) {
    return `<tr class="detail-row" id="detail-${escapeAttr(player.id)}"><td colspan="16">${detailContent(player)}</td></tr>`;
  }

  function detailContent(player) {
    const roster = player.roster || {};
    const isFA = Boolean(roster.is_free_agent);
    const slot = roster.slot || (isFA ? "FA" : "BN");
    const slotLabel = slot === "UTIL" ? "U" : slot;
    const injury = player.injury_status
      ? `<span class="injury">${escapeHtml(String(player.injury_status).slice(0, 6).toUpperCase())}</span>`
      : "";
    const teamLabel = player.team_name ? `${player.team || "—"} · ${player.team_name}` : (player.team || "—");
    const rosterLabel = isFA ? "FA / Waivers" : `${roster.team_name || "—"} · ${slotLabel}`;
    const sampleNote = player.small_sample
      ? `小樣本（${player.sample || 0} 場）`
      : `樣本 ${player.sample || 0} 場`;
    const espnLink = player.espn_id
      ? `<a class="btn btn-ghost" href="https://www.espn.com/nba/player/_/id/${encodeURIComponent(player.espn_id)}" target="_blank" rel="noopener">ESPN 球員頁</a>`
      : "";
    const last7 = player.last7 || {};
    const last14 = player.last14 || {};

    const summary = [
      summaryCard("GP", String(player.gp ?? 0), sampleNote),
      summaryCard("L14 平均", fmtNum(last14.avg_fp, 2), `${last14.games ?? 0} 場`, "accent"),
      summaryCard("本季平均", fmtNum(player.season_avg_fp, 2), `${player.gp ?? 0} 場`),
      summaryCard("單場最高", fmtNum(player.max_fp, 2), "FP"),
      summaryCard("24+ Hit", fmtPct(player.hit24), "地板線"),
      summaryCard("30+ Hit", fmtPct(player.hit30), "核心目標", "accent"),
      summaryCard("3.5G 30+", fmtPct(player.prob30), "1-(1-H)^3.5", "cyan"),
      summaryCard("40+ Hit", fmtPct(player.hit40), "天花板", "orange"),
      summaryCard("3.5G 40+", fmtPct(player.prob40), "1-(1-H)^3.5", "cyan"),
      summaryCard("近 7 平均", fmtNum(last7.avg_fp, 2), `${last7.games ?? 0} 場`),
      summaryCard("MIN L10", fmtNum(player.avg_min, 1), "分鐘"),
      summaryCard("FP/MIN L10", fmtNum(player.fp_per_min_l10, 3), "每分鐘 FP"),
      summaryCard("USG-P", fmtNum(player.usage_proxy, 1), "球權代理"),
    ].join("");

    const gameRows = (player.last10 || []).map((game) => {
      const fp = Number(game.fp || 0);
      const fpClass = fp >= 40 ? "is-elite" : fp >= 30 ? "is-good" : fp >= 24 ? "is-floor" : "";
      const resultClass = String(game.result || "").startsWith("W") ? "result-w" : "result-l";
      const dateLink = `<a href="https://www.espn.com/nba/game/_/gameId/${encodeURIComponent(game.game_id || "")}" target="_blank" rel="noopener">${formatDate(game.date)}</a>`;
      return `<tr>
        <td>${dateLink}</td>
        <td>${game.home ? "vs" : "@"} ${escapeHtml(game.opp || "—")}</td>
        <td><span class="${resultClass}">${escapeHtml(game.result || "—")}</span></td>
        <td>${fmtNum(game.min, 1)}</td>
        <td>${game.pts ?? 0}</td>
        <td>${game.tpm ?? 0}</td>
        <td>${game.reb ?? 0}</td>
        <td>${game.ast ?? 0}</td>
        <td>${game.stl ?? 0}</td>
        <td>${game.blk ?? 0}</td>
        <td>${game.to ?? 0}</td>
        <td class="${Number(game.tf || 0) ? "is-neg" : ""}">${game.tf ?? 0}</td>
        <td class="${Number(game.ff || 0) ? "is-neg" : ""}">${game.ff ?? 0}</td>
        <td><span class="bonus-chips">${bonusChips(game)}</span></td>
        <td class="fp-cell ${fpClass}">${fmtNum(fp, 1)}</td>
      </tr>`;
    }).join("");

    return `<div class="detail">
      <div class="detail-head">
        <div class="detail-avatar">
          <img src="${escapeAttr(player.headshot || "")}" alt="" loading="lazy" decoding="async" onerror="this.style.display='none';this.parentElement.classList.add('fallback')">
          <span>${escapeHtml(initials(player.name))}</span>
        </div>
        <div class="detail-title">
          <h2>${escapeHtml(player.name)} ${injury}</h2>
          <div class="detail-meta">
            <span>${escapeHtml(teamLabel)}</span>
            <span>·</span>
            <span>${escapeHtml(player.position_label || "—")}</span>
            <span>·</span>
            <span>${escapeHtml(rosterLabel)}</span>
            ${player.status ? `<span>·</span><span>${escapeHtml(player.status)}</span>` : ""}
          </div>
        </div>
        <div class="detail-actions">
          ${espnLink}
          <button type="button" class="detail-close" data-close-detail aria-label="關閉明細">×</button>
        </div>
      </div>
      <div class="detail-summary">${summary}</div>
      ${player.injury_detail ? `<p class="injury-detail"><strong>Injury Detail</strong> · ${escapeHtml(player.injury_detail)}</p>` : ""}
      <p class="detail-note">Hit Rate 以最近 20 場計算；3.5G 機率為 <code>1 − (1 − Hit Rate)<sup>3.5</sup></code>，僅供規劃參考。TF/FF 已按球員技術犯規／惡意犯規計入。</p>
      ${gameRows
        ? `<div class="detail-scroll-hint">左右滑動查看完整逐場數據 →</div>
          <div class="detail-table-wrap"><table class="detail-table">
            <thead><tr><th>日期</th><th>對手</th><th>結果</th><th>MIN</th><th>PTS</th><th>3PM</th><th>REB</th><th>AST</th><th>STL</th><th>BLK</th><th>TO</th><th>TF</th><th>FF</th><th>Bonus</th><th>FP</th></tr></thead>
            <tbody>${gameRows}</tbody>
          </table></div>`
        : '<div class="detail-empty">本季尚無出賽紀錄，或此球員尚未進入 ESPN 逐場資料。</div>'}
    </div>`;
  }

  /* ------------------------------------------------------------- mobile modal */
  function isMobileView() {
    return window.matchMedia("(max-width: 700px)").matches;
  }

  function openDetailModal(player) {
    const modal = $("#detail-modal");
    const panel = $("#detail-modal-panel");
    if (!modal || !panel) return;
    const wasHidden = modal.hidden;
    panel.innerHTML = detailContent(player);
    modal.hidden = false;
    document.body.classList.add("modal-open");
    if (wasHidden) {
      requestAnimationFrame(() => {
        const close = panel.querySelector(".detail-close");
        if (close) close.focus({ preventScroll: true });
      });
    }
  }

  function closeDetailModal() {
    const modal = $("#detail-modal");
    const panel = $("#detail-modal-panel");
    if (!modal || modal.hidden) return;
    modal.hidden = true;
    document.body.classList.remove("modal-open");
    if (panel) panel.innerHTML = "";
  }

  /* ---------------------------------------------------------------- events */
  function bindEvents() {
    const search = $("#search");
    if (search) {
      search.addEventListener("input", (event) => {
        state.search = event.target.value;
        const clear = $("#clear-search");
        if (clear) clear.hidden = !state.search;
        clearTimeout(searchTimer);
        searchTimer = setTimeout(renderAll, 60);
      });
    }

    const clearSearch = $("#clear-search");
    if (clearSearch) {
      clearSearch.addEventListener("click", () => {
        state.search = "";
        if (search) search.value = "";
        clearSearch.hidden = true;
        renderAll();
      });
    }

    const sortSelect = $("#sort-select");
    if (sortSelect) {
      sortSelect.addEventListener("change", (event) => setSort(event.target.value));
    }

    const sortDir = $("#sort-dir");
    if (sortDir) {
      sortDir.addEventListener("click", () => {
        state.sortDir = state.sortDir === "asc" ? "desc" : "asc";
        updateSortUI();
        renderTable();
      });
    }

    const hideSmall = $("#hide-small");
    if (hideSmall) {
      hideSmall.addEventListener("change", (event) => {
        state.hideSmall = event.target.checked;
        renderAll();
      });
    }

    const hideInjured = $("#hide-injured");
    if (hideInjured) {
      hideInjured.addEventListener("change", (event) => {
        state.hideInjured = event.target.checked;
        state.expandedId = null;
        renderAll();
      });
    }

    const minAvgMin = $("#min-avg-min");
    if (minAvgMin) {
      minAvgMin.addEventListener("change", (event) => {
        state.minAvgMin = Number(event.target.value) || 0;
        state.expandedId = null;
        renderAll();
      });
    }

    const minGp = $("#min-gp");
    if (minGp) {
      minGp.addEventListener("change", (event) => {
        state.minGp = Number(event.target.value) || 0;
        state.expandedId = null;
        renderAll();
      });
    }

    const ownership = $("#ownership-chips");
    if (ownership) {
      ownership.addEventListener("click", (event) => {
        const button = event.target.closest("[data-ownership]");
        if (!button) return;
        state.ownership = button.dataset.ownership;
        state.expandedId = null;
        renderAll();
      });
    }

    const tabs = $("#position-tabs");
    if (tabs) {
      tabs.addEventListener("click", (event) => {
        const button = event.target.closest("[data-pos]");
        if (!button) return;
        state.position = button.dataset.pos;
        state.expandedId = null;
        renderAll();
      });
    }

    const thead = $("thead");
    if (thead) {
      thead.addEventListener("click", (event) => {
        const th = event.target.closest("th[data-sort]");
        if (!th) return;
        setSort(th.dataset.sort, true);
      });
    }

    const tbody = $("#players-body");
    if (tbody) {
      tbody.addEventListener("click", (event) => {
        if (event.target.closest("[data-reset]")) {
          resetFilters();
          return;
        }
        if (event.target.closest("[data-close-detail]")) {
          state.expandedId = null;
          renderTable();
          return;
        }
        const expand = event.target.closest("[data-expand]");
        if (expand) {
          event.stopPropagation();
          toggleExpand(expand.dataset.expand);
          return;
        }
        const row = event.target.closest("tr.player-row");
        if (row) toggleExpand(row.dataset.playerId);
      });

      tbody.addEventListener("keydown", (event) => {
        if (event.key !== "Enter" && event.key !== " ") return;
        const row = event.target.closest("tr.player-row");
        if (!row) return;
        event.preventDefault();
        toggleExpand(row.dataset.playerId);
      });
    }

    const modal = $("#detail-modal");
    if (modal) {
      modal.addEventListener("click", (event) => {
        if (event.target.closest("[data-close-detail]")) {
          state.expandedId = null;
          renderTable();
        }
      });
    }

    let resizeTimer = null;
    window.addEventListener("resize", () => {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(() => {
        if (state.meta) renderTable();
      }, 150);
    });

    const copy = $("#copy-csv");
    if (copy) {
      copy.addEventListener("click", async () => {
        const url = new URL("data/fantasy_rankings.csv", window.location.href).href;
        try {
          await navigator.clipboard.writeText(url);
          toast("已複製 CSV 連結");
        } catch (error) {
          window.prompt("請手動複製 CSV 連結：", url);
        }
      });
    }

    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && state.expandedId) {
        state.expandedId = null;
        renderTable();
      }
    });
  }

  function toggleExpand(playerId) {
    state.expandedId = state.expandedId === playerId ? null : playerId;
    renderTable();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
