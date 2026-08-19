const $ = (sel) => document.querySelector(sel);
const output = $("#output");
let selectedTool = null;
let selectedPrompt = null;
let selectedWizardEntry = null;

let cachedTransactions = [];
let selectedTransactionId = null;
let chatInFlight = false;
let chatAbortController = null;
let chatRequestCounter = 0;
let sendChatPromise = null;
let chatSubmitLock = false;
let lastChatSubmitKey = "";
let lastChatSubmitAt = 0;
let lastToolResult = null;
let showingRawOutput = false;
const fabricCardsState = new WeakMap();
const serviceCardsState = new WeakMap();
const cardCompareState = new WeakMap();
let fabricDetailDrawer = null;

const EQL_EXAMPLE = ".namespace.resources.cr.core_eda_nokia_com.v1.toponode";
// Verified via API; alarms example also works: EQL_EXAMPLE_ALARMS

const EQL_EXAMPLE_ALARMS = '.namespace.alarms.v1.alarm where (cleared = "false")';
const EQL_HISTORY_KEY = "eda_eql_history_v1";
const EQL_HISTORY_LIMIT = 20;
let eqlSuggestTimer = null;
let eqlSuggestItems = [];
let eqlSuggestActive = -1;
let eqlHistoryTooltipEl = null;
let eqlHistoryTooltipTimer = null;
let eqlTabInitialized = false;

function loadEqlHistory() {
  try {
    return JSON.parse(localStorage.getItem(EQL_HISTORY_KEY) || "[]");
  } catch {
    return [];
  }
}

function saveEqlHistory(query) {
  const q = (query || "").trim();
  if (!q) return;
  const items = loadEqlHistory().filter((x) => x !== q);
  items.unshift(q);
  localStorage.setItem(EQL_HISTORY_KEY, JSON.stringify(items.slice(0, EQL_HISTORY_LIMIT)));
  renderEqlHistory();
}

function ensureEqlHistoryTooltip() {
  if (eqlHistoryTooltipEl) return eqlHistoryTooltipEl;
  eqlHistoryTooltipEl = document.createElement("div");
  eqlHistoryTooltipEl.id = "eql-history-tooltip";
  eqlHistoryTooltipEl.className = "eql-history-tooltip hidden";
  eqlHistoryTooltipEl.setAttribute("role", "tooltip");
  document.body.appendChild(eqlHistoryTooltipEl);
  return eqlHistoryTooltipEl;
}

function positionEqlHistoryTooltip(anchorEl) {
  const tip = eqlHistoryTooltipEl;
  if (!tip || !anchorEl) return;
  const rect = anchorEl.getBoundingClientRect();
  const margin = 10;
  const gap = 12;
  let left = rect.left - tip.offsetWidth - gap;
  if (left < margin) {
    left = Math.min(rect.right + gap, window.innerWidth - tip.offsetWidth - margin);
  }
  let top = rect.top;
  const maxTop = window.innerHeight - tip.offsetHeight - margin;
  if (top > maxTop) top = Math.max(margin, maxTop);
  tip.style.left = `${Math.max(margin, left)}px`;
  tip.style.top = `${Math.max(margin, top)}px`;
}

function showEqlHistoryTooltip(text, anchorEl) {
  clearTimeout(eqlHistoryTooltipTimer);
  eqlHistoryTooltipTimer = setTimeout(() => {
    const tip = ensureEqlHistoryTooltip();
    tip.textContent = text;
    tip.classList.remove("hidden");
    positionEqlHistoryTooltip(anchorEl);
    requestAnimationFrame(() => positionEqlHistoryTooltip(anchorEl));
  }, 180);
}

function hideEqlHistoryTooltip() {
  clearTimeout(eqlHistoryTooltipTimer);
  eqlHistoryTooltipEl?.classList.add("hidden");
}

function renderEqlHistory() {
  const list = $("#eql-history");
  if (!list) return;
  hideEqlHistoryTooltip();
  const items = loadEqlHistory();
  list.innerHTML = "";
  if (!items.length) {
    const li = document.createElement("li");
    li.className = "muted";
    li.textContent = "No queries yet.";
    list.appendChild(li);
    return;
  }
  for (const q of items) {
    const li = document.createElement("li");
    li.className = "eql-history-item";
    li.tabIndex = 0;
    li.textContent = q;
    li.setAttribute("aria-label", q);
    const showTip = () => showEqlHistoryTooltip(q, li);
    const hideTip = () => hideEqlHistoryTooltip();
    li.addEventListener("mouseenter", showTip);
    li.addEventListener("mouseleave", hideTip);
    li.addEventListener("focus", showTip);
    li.addEventListener("blur", hideTip);
    li.onclick = () => {
      const input = $("#eql-tab-input");
      if (input) {
        input.value = q;
        input.focus();
        scheduleEqlSuggest();
      }
      hideEqlSuggest();
      hideTip();
    };
    li.onkeydown = (ev) => {
      if (ev.key === "Enter") {
        ev.preventDefault();
        li.click();
        runEqlTabQuery(q).catch((err) => showOutput(err.message, true));
      }
    };
    list.appendChild(li);
  }
}

function hideEqlSuggest() {
  const box = $("#eql-suggest");
  if (box) {
    box.classList.add("hidden");
    box.innerHTML = "";
  }
  eqlSuggestItems = [];
  eqlSuggestActive = -1;
}


function clearEqlQuery() {
  if (typeof eqlLiveIsOn === "function" && eqlLiveIsOn()) stopEqlLive({ silent: true });
  const input = $("#eql-tab-input");
  if (input) {
    input.value = "";
    input.focus();
  }
  hideEqlSuggest();
  updateEqlSuggestSource("");
  const results = $("#eql-results");
  if (results) {
    results.classList.add("hidden");
    results.innerHTML = "";
  }
}

function updateEqlSuggestSource(source) {
  const el = $("#eql-suggest-source");
  if (!el) return;
  if (source === "native") el.textContent = "(native EDA)";
  else if (source === "local") el.textContent = "(local catalog)";
  else el.textContent = "";
}

function showEqlSuggest(items, mode = "", source = "") {
  updateEqlSuggestSource(source);
  const box = $("#eql-suggest");
  if (!box) return;
  eqlSuggestItems = items || [];
  eqlSuggestActive = 0;
  box.innerHTML = "";
  if (!eqlSuggestItems.length) {
    box.classList.add("hidden");
    return;
  }
  if (mode) {
    const hint = document.createElement("li");
    hint.className = "eql-suggest-hint";
    hint.textContent = mode === "filter" ? "Filters & where — Tab/Enter: apply · Ctrl+Enter: run query · ↑↓: browse" : mode === "fields" ? "Fields — Tab/Enter: add clause · Ctrl+Enter: run query" : "Path segments — Tab/Enter: next segment · Ctrl+Enter: run query";
    box.appendChild(hint);
  }
  eqlSuggestItems.forEach((item, idx) => {
    const li = document.createElement("li");
    li.dataset.idx = String(idx);
    li.className = idx === 0 ? "active" : "";
    const eqlText = item.completion_type === "filter" ? (item.path || item.description || item.eql || "") : (item.eql || item.path || "");
    const desc = item.completion_type === "filter" ? (item.eql ? ` → ${item.eql}` : "") : (item.description ? ` — ${item.description}` : "");
    li.innerHTML = `<span class="suggest-label">${escapeHtml(item.label || "")}</span><span class="suggest-eql">${escapeHtml(eqlText)}</span><span class="suggest-desc">${escapeHtml(desc)}</span>`;
    li.onclick = () => { eqlSuggestActive = idx; applyEqlSuggestion(item); };
    box.appendChild(li);
  });
  box.classList.remove("hidden");
}

function applyEqlSuggestion(item) {
  const input = $("#eql-tab-input");
  if (!input || !item?.eql) return;
  input.value = item.eql;
  const cursor = typeof item.cursor_after === "number" ? item.cursor_after : input.value.length;
  input.focus();
  try { input.setSelectionRange(cursor, cursor); } catch { /* ignore */ }
  hideEqlSuggest();
  if (item?.completion_type === "segment" || item?.completion_type === "filter" || item?.completion_type === "fields" || item?.completion_type === "action") {
    fetchEqlSuggestions(input.value, cursor);
  }
}

async function fetchEqlSuggestions(text, cursor = null) {
  const q = text ?? "";
  const pos = cursor ?? ($("#eql-tab-input")?.selectionStart ?? q.length);
  try {
    const res = await fetch(`/api/eql/suggest?q=${encodeURIComponent(q)}&limit=30&cursor=${encodeURIComponent(pos)}`, { credentials: "same-origin" });
    const body = await res.json();
    showEqlSuggest(body.suggestions || [], body.mode || "", body.source || "");
  } catch {
    hideEqlSuggest();
  }
}

function scheduleEqlSuggest() {
  clearTimeout(eqlSuggestTimer);
  eqlSuggestTimer = setTimeout(() => {
    const input = $("#eql-tab-input");
    fetchEqlSuggestions(input?.value || "", input?.selectionStart ?? undefined);
  }, 180);
}

function openEqlTab(query = "") {
  const tab = document.querySelector('.tab[data-tab="eql"]');
  tab?.click();
  const input = $("#eql-tab-input");
  if (input && query) input.value = query;
  input?.focus();
}


async function renderEqlTabResults(result, eqlQuery = "") {
  const panel = $("#eql-results");
  try {
    const display = await api("/api/tools/format", {
      method: "POST",
      body: JSON.stringify({ name: "run_eda_eql", result: { ...result, eql: eqlQuery || result?.eql } }),
    });
    if (panel && (display?.type === "table" || display?.type === "service_cards" || display?.type === "cr_list_cards")) {
      panel.classList.remove("hidden");
      panel.innerHTML = "";
      const h = document.createElement("h3");
      h.className = "output-title";
      h.textContent = display.summary ? `${display.title || "EQL Query"} — ${display.summary}` : (display.title || "EQL Query");
      panel.appendChild(h);
      const cards = renderResourceCards(display);
      if (cards) {
        panel.appendChild(cards);
      } else {
        const table = renderDisplayTable(display);
        if (table) {
          table.className = "chat-table";
          const wrap = document.createElement("div");
          wrap.className = "output-table-wrap scroll-region";
          wrap.appendChild(table);
          panel.appendChild(wrap);
        }
      }
    }
    await showToolOutput("run_eda_eql", { ...result, eql: eqlQuery || result?.eql });
  } catch {
    await showToolOutput("run_eda_eql", result);
  }
}


function eqlUserPreserveFields(query) {
  return /\bfields\s*\[/i.test(query || "");
}

async function runEqlTabQuery(query) {
  const eql = (query ?? $("#eql-tab-input")?.value ?? "").trim();
  if (!eql) throw new Error("EQL query is required");
  const namespace = ($("#eql-tab-namespace")?.value || "").trim();
  const scoped = scopeEqlToNamespace(eql, namespace);
  saveEqlHistory(eql);
  hideEqlSuggest();
  const result = await api("/api/eql/run", {
    method: "POST",
    body: JSON.stringify({ eql: scoped, preserve_fields: eqlUserPreserveFields(eql) }),
  });
  eqlLastResultRows = extractEqlRows(result);
  populateCompareNodesFromRows(eqlLastResultRows, scoped || eql);
  await renderEqlTabResults(result, scoped);
  try {
    persistEqlTabUi();
  } catch {
    /* ignore */
  }
  $("#eql-tab-input")?.focus();
  return result;
}


// ---------------------------------------------------------------- EQL live mode
// Opt-in "show on change": server streams EDA's native /events EQL subscription and
// falls back to periodic re-query for paths that cannot stream. Tokens stay
// server-side; the browser authenticates with its session cookie only.
let eqlLiveSocket = null;
let eqlLiveActive = false;
let eqlLiveQuery = "";
let eqlLiveTransport = "";
/** Server's explanation for falling back to polling — kept so it survives snapshots. */
let eqlLiveReason = "";
let eqlLivePollIntervalMs = 0;
let eqlLiveLastUpdate = 0;
let eqlLiveClosingByUser = false;
let eqlLiveReconnectTimer = null;
let eqlLiveReconnectAttempt = 0;
let eqlLiveClockTimer = null;
let eqlLivePersistedAt = 0;
// Bumped on every start/stop so an in-flight async render can tell it is stale.
let eqlLiveGeneration = 0;

function eqlLiveIsOn() {
  return eqlLiveActive;
}

function setEqlLiveIndicator(state, detail = "", counts = null) {
  const wrap = $("#eql-live-status");
  const dot = $("#eql-live-dot");
  const text = $("#eql-live-state-text");
  const changes = $("#eql-live-changes");
  if (!wrap) return;
  // "stopped" stays visible so the last-update time survives after Stop; the pill is
  // only hidden by a silent stop (Clear / tab teardown / page unload).
  wrap.classList.remove("hidden");
  // A polled query is "live" to the state machine but must never look like a stream.
  const effective = state === "live" && eqlLiveTransport === "poll" ? "polling" : state;
  if (dot) dot.className = `eql-live-dot eql-live-dot-${effective}`;
  const pollLabel = `polled every ${Math.round((eqlLivePollIntervalMs || 8000) / 1000)}s`;
  const labels = {
    connecting: "connecting…",
    connected: "connected",
    live: eqlLiveTransport === "poll" ? pollLabel : "streaming",
    polling: pollLabel,
    reconnecting: "reconnecting…",
    stopped: "stopped",
    error: "error",
  };
  if (text) {
    text.textContent = labels[effective] || effective;
    text.title = detail || eqlLiveReason || "";
  }
  wrap.classList.toggle("is-poll", effective === "polling");
  if (changes) {
    if (counts && (counts.added || counts.changed || counts.removed)) {
      const parts = [];
      if (counts.added) parts.push(`+${counts.added}`);
      if (counts.changed) parts.push(`~${counts.changed}`);
      if (counts.removed) parts.push(`-${counts.removed}`);
      changes.textContent = parts.join(" ");
      changes.title = `${counts.added || 0} added, ${counts.changed || 0} changed, ${counts.removed || 0} removed`;
    } else {
      changes.textContent = "";
      changes.title = "";
    }
  }
  updateEqlLiveClock();
  syncEqlTransportUi();
  renderEqlTransportNote();
}

function updateEqlLiveClock() {
  const el = $("#eql-live-updated");
  if (!el) return;
  if (!eqlLiveLastUpdate) {
    el.textContent = "";
    return;
  }
  const secs = Math.max(0, Math.round((Date.now() - eqlLiveLastUpdate) / 1000));
  const stamp = new Date(eqlLiveLastUpdate).toLocaleTimeString();
  el.textContent = secs < 2 ? `updated just now` : `updated ${secs}s ago`;
  el.title = `Last update ${stamp}`;
}

function setEqlLiveButton(on) {
  const btn = $("#eql-live-toggle");
  if (btn) {
    btn.classList.toggle("primary", on);
    btn.classList.toggle("secondary", !on);
    btn.classList.toggle("eql-live-on", on);
    btn.setAttribute("aria-pressed", on ? "true" : "false");
    btn.textContent = on ? "Live ●" : "Live";
    btn.title = on
      ? "Stop live updates and close the subscription"
      : "Stream results as state changes (EDA /events)";
  }
  $("#eql-live-interval")?.classList.toggle("hidden", !on);
  $("#eql-compare-follow-wrap")?.classList.toggle("hidden", !on);
  syncEqlTransportUi();
}

/* ===== Streaming vs polling: which one am I actually getting? ===== */

const EQL_POLLED_PATHS_KEY = "eda_eql_polled_paths_v1";

/** Path part of a query, i.e. everything before `where` / `fields` / a filter. */
function eqlQueryPathKey(eql) {
  const text = String(eql || "").trim();
  if (!text) return "";
  return text.split(/\s+/)[0] || "";
}

// Cached because the pre-run warning is re-evaluated on every keystroke.
let polledPathsCache = null;

function loadPolledPaths() {
  if (polledPathsCache) return polledPathsCache;
  try {
    const raw = JSON.parse(localStorage.getItem(EQL_POLLED_PATHS_KEY) || "[]");
    polledPathsCache = Array.isArray(raw) ? raw.filter((p) => typeof p === "string") : [];
  } catch {
    polledPathsCache = [];
  }
  return polledPathsCache;
}

function savePolledPaths(paths) {
  polledPathsCache = paths.slice(-80);
  try {
    localStorage.setItem(EQL_POLLED_PATHS_KEY, JSON.stringify(polledPathsCache));
  } catch (_) {
    /* quota / private mode — the warning is a nicety, never a hard requirement */
  }
}

/**
 * Streamability is only discoverable at runtime (the server registers the stream
 * and watches whether it produces rows), so remember the verdict per path and warn
 * before the next run instead of making the user press Live to find out again.
 */
function rememberPolledPath(eql) {
  const key = eqlQueryPathKey(eql);
  if (!key) return;
  const paths = loadPolledPaths();
  if (!paths.includes(key)) savePolledPaths([...paths, key]);
}

function forgetPolledPath(eql) {
  const key = eqlQueryPathKey(eql);
  if (!key) return;
  const paths = loadPolledPaths();
  if (paths.includes(key)) savePolledPaths(paths.filter((p) => p !== key));
}

function isKnownPolledPath(eql) {
  const key = eqlQueryPathKey(eql);
  return !!key && loadPolledPaths().includes(key);
}

/** The poll interval only has any effect while polling — say so rather than imply it. */
function syncEqlTransportUi() {
  const sel = $("#eql-live-interval");
  if (!sel) return;
  const streaming = eqlLiveActive && eqlLiveTransport === "stream";
  sel.disabled = streaming;
  sel.title = streaming
    ? "Ignored — this path streams natively, so updates arrive as state changes"
    : "How often the query is re-run when a path cannot stream natively";
}

/**
 * The banner the pill cannot carry: whether this query is genuinely streamed or
 * quietly re-run on a timer, why, and — before Live is even pressed — whether the
 * path polled last time.
 */
function renderEqlTransportNote() {
  const box = $("#eql-live-transport-note");
  if (!box) return;
  box.className = "eql-live-transport-note";
  box.textContent = "";

  const strong = (t) => {
    const el = document.createElement("strong");
    el.textContent = t;
    return el;
  };
  const plain = (t) => document.createTextNode(t);

  if (!eqlLiveActive) {
    const raw = ($("#eql-tab-input")?.value || "").trim();
    if (raw && isKnownPolledPath(raw)) {
      box.classList.add("is-poll", "is-hint");
      box.appendChild(strong("Heads-up: this path polls."));
      box.appendChild(
        plain(" Live last ran it on a timer because EDA produced no native event stream for it.")
      );
      return;
    }
    box.classList.add("hidden");
    return;
  }

  if (eqlLiveTransport === "poll") {
    const secs = Math.round((eqlLivePollIntervalMs || 8000) / 1000);
    box.classList.add("is-poll");
    box.appendChild(strong("Polled, not streamed."));
    box.appendChild(
      plain(` This query is re-run every ${secs}s — changes show up on the next poll, not as they happen.`)
    );
    if (eqlLiveReason) {
      const why = document.createElement("span");
      why.className = "eql-live-transport-why";
      why.textContent = ` Reason: ${eqlLiveReason}`;
      box.appendChild(why);
    }
    return;
  }

  if (eqlLiveTransport === "stream") {
    box.classList.add("is-stream");
    box.appendChild(strong("Streaming natively."));
    box.appendChild(plain(" Updates are pushed by EDA /events as state changes."));
    return;
  }

  box.classList.add("is-pending");
  box.appendChild(plain("Working out whether this path can stream natively…"));
}

function eqlLiveWsUrl() {
  const scheme = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${scheme}//${window.location.host}/api/eql/stream`;
}

function stopEqlLive({ silent = false } = {}) {
  eqlLiveActive = false;
  eqlLiveClosingByUser = true;
  eqlLiveGeneration += 1;
  eqlLiveReconnectAttempt = 0;
  clearTimeout(eqlLiveReconnectTimer);
  eqlLiveReconnectTimer = null;
  clearInterval(eqlLiveClockTimer);
  eqlLiveClockTimer = null;
  const sock = eqlLiveSocket;
  eqlLiveSocket = null;
  if (sock) {
    try {
      if (sock.readyState === WebSocket.OPEN) sock.send(JSON.stringify({ action: "stop" }));
    } catch (_) {
      /* ignore */
    }
    try {
      sock.close();
    } catch (_) {
      /* ignore */
    }
  }
  eqlLiveTransport = "";
  setEqlLiveButton(false);
  if (!silent) setEqlLiveIndicator("stopped", "stopped by user");
  else $("#eql-live-status")?.classList.add("hidden");
  renderEqlTransportNote();
  try {
    persistEqlTabUi();
  } catch (_) {
    /* ignore */
  }
}

function startEqlLive() {
  const raw = ($("#eql-tab-input")?.value || "").trim();
  if (!raw) {
    showOutput("EQL query is required for Live mode", true);
    return;
  }
  const namespace = ($("#eql-tab-namespace")?.value || "").trim();
  eqlLiveQuery = scopeEqlToNamespace(raw, namespace);
  saveEqlHistory(raw);
  hideEqlSuggest();

  eqlLiveActive = true;
  eqlLiveClosingByUser = false;
  eqlLiveGeneration += 1;
  eqlLiveTransport = "";
  eqlLiveReason = "";
  eqlLivePollIntervalMs = Number($("#eql-live-interval")?.value || 8000);
  setEqlLiveButton(true);
  setEqlLiveIndicator("connecting", "opening subscription");
  clearInterval(eqlLiveClockTimer);
  eqlLiveClockTimer = setInterval(updateEqlLiveClock, 1000);
  openEqlLiveSocket();
}

function openEqlLiveSocket() {
  if (!eqlLiveActive) return;
  let sock;
  try {
    sock = new WebSocket(eqlLiveWsUrl());
  } catch (err) {
    setEqlLiveIndicator("error", err?.message || "cannot open socket");
    return;
  }
  eqlLiveSocket = sock;

  sock.onopen = () => {
    eqlLiveReconnectAttempt = 0;
    const interval = Number($("#eql-live-interval")?.value || 8000);
    sock.send(
      JSON.stringify({
        action: "start",
        eql: eqlLiveQuery,
        mode: "auto",
        poll_interval_ms: interval,
        preserve_fields: eqlUserPreserveFields(eqlLiveQuery),
      }),
    );
  };

  sock.onmessage = (ev) => {
    let msg;
    try {
      msg = JSON.parse(ev.data);
    } catch {
      return;
    }
    handleEqlLiveMessage(msg);
  };

  sock.onerror = () => {
    if (eqlLiveActive) setEqlLiveIndicator("reconnecting", "socket error");
  };

  sock.onclose = () => {
    if (eqlLiveSocket === sock) eqlLiveSocket = null;
    if (!eqlLiveActive || eqlLiveClosingByUser) return;
    eqlLiveReconnectAttempt += 1;
    const delay = Math.min(1000 * 2 ** (eqlLiveReconnectAttempt - 1), 15000);
    setEqlLiveIndicator("reconnecting", `retry in ${Math.round(delay / 1000)}s`);
    clearTimeout(eqlLiveReconnectTimer);
    eqlLiveReconnectTimer = setTimeout(openEqlLiveSocket, delay);
  };
}

function handleEqlLiveMessage(msg) {
  if (!msg || typeof msg !== "object") return;
  // Messages already in flight when Stop was pressed must not revive the indicator.
  if (!eqlLiveActive && msg.type !== "error") return;
  if (msg.type === "status") {
    if (msg.transport) eqlLiveTransport = msg.transport;
    if (msg.poll_interval_ms) eqlLivePollIntervalMs = msg.poll_interval_ms;
    if (msg.state === "polling") {
      // The server only explains the fallback once, in this status message.
      eqlLiveReason = msg.detail || "";
      rememberPolledPath(eqlLiveQuery);
    } else if (msg.state === "live") {
      eqlLiveReason = "";
      forgetPolledPath(eqlLiveQuery);
    }
    setEqlLiveIndicator(msg.state || "connected", msg.detail || "");
    return;
  }
  if (msg.type === "error") {
    if (msg.auth) {
      stopEqlLive({ silent: true });
      handleSessionExpired(msg.message);
      return;
    }
    if (eqlLiveActive) setEqlLiveIndicator("error", msg.message || "stream error");
    showOutput(msg.message || "Live stream error", true);
    return;
  }
  if (msg.type === "snapshot") {
    if (msg.transport) eqlLiveTransport = msg.transport;
    if (msg.poll_interval_ms) eqlLivePollIntervalMs = msg.poll_interval_ms;
    eqlLiveLastUpdate = (msg.ts ? msg.ts * 1000 : Date.now()) || Date.now();
    renderEqlLiveSnapshot(msg, eqlLiveGeneration).catch((e) => showOutput(e.message, true));
  }
}

function eqlLiveMetaLine(msg) {
  const meta = document.createElement("div");
  meta.className = "eql-live-meta";
  const transportLabel =
    msg.transport === "poll"
      ? `polling every ${Math.round((msg.poll_interval_ms || 8000) / 1000)}s (not true streaming)`
      : msg.transport === "query"
        ? "initial query"
        : "live stream (EDA /events)";
  const c = msg.counts || {};
  const changeTxt =
    c.added || c.changed || c.removed
      ? ` · ${c.added || 0} added, ${c.changed || 0} changed, ${c.removed || 0} removed`
      : "";
  meta.textContent = `${transportLabel} · ${new Date(eqlLiveLastUpdate).toLocaleTimeString()}${changeTxt}`;
  if (msg.truncated) {
    meta.textContent += ` · truncated at ${msg.max_rows} rows`;
    meta.classList.add("eql-live-meta-warn");
  }
  return meta;
}

// Tables are rebuilt wholesale each tick, which would otherwise reset the user's
// scroll position every time an update lands.
function captureScroll(container) {
  const wrap = container?.querySelector(".output-table-wrap");
  return wrap ? { top: wrap.scrollTop, left: wrap.scrollLeft } : null;
}

function restoreScroll(container, pos) {
  if (!pos) return;
  const wrap = container?.querySelector(".output-table-wrap");
  if (!wrap) return;
  wrap.scrollTop = pos.top;
  wrap.scrollLeft = pos.left;
}

async function renderEqlLiveSnapshot(msg, generation) {
  const panel = $("#eql-results");
  const rich = $("#output-rich");
  const result = msg.result || {};
  const prevPanelScroll = captureScroll(panel);
  const prevRichScroll = captureScroll(rich);

  const display = await api("/api/tools/format", {
    method: "POST",
    body: JSON.stringify({ name: "run_eda_eql", result: { ...result, eql: msg.eql } }),
  });

  // Stop may have been pressed while that request was in flight — a stale render
  // would otherwise repaint the table and revive the "streaming" indicator.
  if (generation !== eqlLiveGeneration) return;

  // Keep Set A / Set B compare + SRL/SROS node highlighting in sync with live rows.
  eqlLastResultRows = extractEqlRows(result);
  populateCompareNodesFromRows(eqlLastResultRows, msg.eql || eqlLiveQuery);

  if (panel) {
    panel.classList.remove("hidden");
    panel.innerHTML = "";
    const h = document.createElement("h3");
    h.className = "output-title";
    const base = display?.title || "EQL Query";
    h.textContent = display?.summary ? `${base} — ${display.summary}` : base;
    panel.appendChild(h);
    panel.appendChild(eqlLiveMetaLine(msg));

    const cards = renderResourceCards(display);
    if (cards) {
      panel.appendChild(cards);
    } else {
      const table = renderDisplayTable(display, msg.row_flags || null);
      if (table) {
        table.className = "chat-table";
        const wrap = document.createElement("div");
        wrap.className = "output-table-wrap scroll-region";
        wrap.appendChild(table);
        panel.appendChild(wrap);
      }
    }
    restoreScroll(panel, prevPanelScroll);
  }

  // Mirror into the Output panel too: that is where the EQL tab's results are
  // actually readable, so live ticks must land there and not leave a stale snapshot.
  renderToolOutputDisplay(display, result, msg.row_flags || null);
  if (rich && !rich.classList.contains("hidden")) {
    // Freshness indicator on the panel the user is actually watching.
    const title = rich.querySelector(".output-title");
    const meta = eqlLiveMetaLine(msg);
    if (title) title.insertAdjacentElement("afterend", meta);
    else rich.prepend(meta);
    restoreScroll(rich, prevRichScroll);
  }

  setEqlLiveIndicator(msg.transport === "poll" ? "polling" : "live", eqlLiveReason, msg.counts);
  maybeRefreshCompareFromLive();

  // Throttle persistence: live can tick sub-second, localStorage writes must not.
  if (Date.now() - eqlLivePersistedAt > 5000) {
    eqlLivePersistedAt = Date.now();
    try {
      persistEqlTabUi();
    } catch (_) {
      /* ignore */
    }
  }
}

function toggleEqlLive() {
  if (eqlLiveActive) stopEqlLive();
  else startEqlLive();
}

async function appendChatToolResult(toolName, result, opts = {}) {
  const box = opts.mount || $("#chat-messages");
  if (!box) return;
  try {
    const formatName = toolName === "query_eda_view" || toolName === "eql" ? toolName : (toolName || "run_eda_eql");
    const payload = { name: formatName, result: { ...result, view: result?.view } };
    const display = await api("/api/tools/format", { method: "POST", body: JSON.stringify(payload) });
    const wrap = document.createElement("div");
    wrap.className = "chat-bubble data-view";
    if (display?.title) {
      const h = document.createElement("h4");
      h.className = "chat-data-title";
      h.textContent = display.summary ? `${display.title} — ${display.summary}` : display.title;
      wrap.appendChild(h);
    }
    const cards = renderResourceCards(display);
    const table = renderDisplayTable(display);
    if (cards) wrap.appendChild(cards);
    else if (table) {
      const scroll = document.createElement("div");
      scroll.className = "chat-table-wrap scroll-region";
      scroll.appendChild(table);
      wrap.appendChild(scroll);
    } else if (display?.markdown) {
      const p = document.createElement("div");
      p.className = display.report ? "chat-prose cr-report" : "chat-prose";
      p.appendChild(renderDocsMarkdown(display.markdown));
      wrap.appendChild(p);
    }
    box.appendChild(wrap);
    const scrollBox = document.getElementById("chat-messages") || box;
    scrollBox.scrollTop = scrollBox.scrollHeight;
    showOutput({ tool: toolName, summary: display?.summary || display?.title });
    schedulePersistChatUi();
  } catch (e) {
    appendChatBubble("assistant", e.message, "error");
  }
}

let lastChatEqlSuggestions = [];

async function runEqlFromChat(suggestion) {
  if (!suggestion?.eql && !suggestion?.tool && !suggestion?.arguments?.view) return;
  const tool = suggestion.tool || (suggestion.arguments?.view ? "query_eda_view" : "run_eda_eql");
  if (suggestion.eql) saveEqlHistory(suggestion.eql);
  const box = $("#chat-messages");
  const turn = document.createElement("div");
  turn.className = "chat-eql-turn";
  if (box) {
    box.appendChild(turn);
    box.scrollTop = box.scrollHeight;
  }
  // Options above this turn's result so the next pick stays near the output
  if (lastChatEqlSuggestions?.length) {
    appendEqlSuggestionCards(lastChatEqlSuggestions, {
      mount: turn,
      selected: suggestion,
      title: `EQL options (${lastChatEqlSuggestions.length}) — review result below, then pick next:`,
    });
  }
  const result = await api("/api/eql/run", {
    method: "POST",
    body: JSON.stringify({
      tool,
      eql: suggestion.eql,
      arguments: suggestion.arguments || {},
    }),
  });
  await appendChatToolResult(tool, result, { mount: turn });
}

function appendEqlSuggestionCards(suggestions, opts = {}) {
  if (!suggestions?.length) return;
  lastChatEqlSuggestions = suggestions;
  const box = opts.mount || $("#chat-messages");
  if (!box) return;
  const wrap = document.createElement("div");
  wrap.className = "chat-eql-suggestions";
  const title = document.createElement("div");
  title.className = "chat-suggestion-label";
  title.textContent = opts.title || `EQL options (${suggestions.length}) — pick one:`;
  wrap.appendChild(title);

  const row = document.createElement("div");
  row.className = "chat-eql-dropdown-row";
  const select = document.createElement("select");
  select.className = "chat-eql-select";
  select.setAttribute("aria-label", "EQL query options");

  const grouped = {};
  for (const s of suggestions) {
    const plat = (s.platform || s.surface || "other").toString().toUpperCase();
    const kind = (s.kind || "general").toString();
    const gkey = `${plat} · ${kind}`;
    if (!grouped[gkey]) grouped[gkey] = [];
    grouped[gkey].push(s);
  }
  for (const [gkey, items] of Object.entries(grouped)) {
    const og = document.createElement("optgroup");
    og.label = gkey;
    for (const s of items) {
      const opt = document.createElement("option");
      const flags = [];
      if (s.counter_only) flags.push("counter");
      if (s.cli_only) flags.push("CLI-only");
      if (s.note_only) flags.push("note");
      const flagTxt = flags.length ? ` [${flags.join(", ")}]` : "";
      opt.value = String(suggestions.indexOf(s));
      opt.textContent = `${s.label || "Query"}${flagTxt}`;
      opt.title = s.description || s.eql || "";
      og.appendChild(opt);
    }
    select.appendChild(og);
  }

  const desc = document.createElement("div");
  desc.className = "chat-eql-desc";
  const pathEl = document.createElement("div");
  pathEl.className = "chat-eql-path";

  function syncMeta() {
    const s = suggestions[Number(select.value)] || suggestions[0];
    if (!s) return;
    const flags = [];
    if (s.counter_only) flags.push("counter-only");
    if (s.cli_only) flags.push("CLI-only");
    if (s.note_only) flags.push("note");
    desc.textContent = [s.description || s.reason || "", flags.length ? `(${flags.join(", ")})` : ""]
      .filter(Boolean)
      .join(" ");
    pathEl.textContent = s.eql || "";
  }
  select.addEventListener("change", syncMeta);
  if (opts.selected) {
    const idx = suggestions.indexOf(opts.selected);
    if (idx >= 0) select.value = String(idx);
    else {
      const byEql = suggestions.findIndex((s) => s?.eql && s.eql === opts.selected.eql);
      if (byEql >= 0) select.value = String(byEql);
    }
  }
  syncMeta();

  const runBtn = document.createElement("button");
  runBtn.type = "button";
  runBtn.className = "btn secondary";
  runBtn.textContent = "Run";
  runBtn.onclick = () => {
    const s = suggestions[Number(select.value)];
    if (s) runEqlFromChat(s).catch((e) => showOutput(e.message, true));
  };
  const tabBtn = document.createElement("button");
  tabBtn.type = "button";
  tabBtn.className = "btn secondary";
  tabBtn.textContent = "Open in EQL tab";
  tabBtn.onclick = () => {
    const s = suggestions[Number(select.value)];
    if (s) openEqlTab(s.eql || "");
  };
  const saveBtn = document.createElement("button");
  saveBtn.type = "button";
  saveBtn.className = "btn secondary";
  saveBtn.textContent = "Save as alias";
  saveBtn.onclick = () => {
    const s = suggestions[Number(select.value)];
    if (!s) return;
    const draft = s.save_alias || {
      alias: (s.label || "cli mapping").toLowerCase(),
      title: s.label || "CLI mapping",
      platform: s.platform || "any",
      category: s.kind || "general",
      description: s.description || "",
      eql: s.eql || "",
      cli_only: !!s.cli_only,
      counter_only: !!s.counter_only,
      note_only: !!s.note_only,
    };
    openEqlTab(draft.eql || s.eql || "");
    openEqlAliasDialog({
      alias: draft.alias,
      title: draft.title,
      platform: draft.platform || "any",
      category: draft.category || "general",
      description: draft.description || "",
      eql: draft.eql || s.eql || "",
      enabled: true,
      cli_only: !!draft.cli_only,
      counter_only: !!draft.counter_only,
      note_only: !!draft.note_only,
    });
  };

  row.appendChild(select);
  row.appendChild(runBtn);
  row.appendChild(tabBtn);
  row.appendChild(saveBtn);
  wrap.appendChild(row);
  wrap.appendChild(desc);
  wrap.appendChild(pathEl);
  box.appendChild(wrap);
  const scrollBox = document.getElementById("chat-messages") || box;
  scrollBox.scrollTop = scrollBox.scrollHeight;
}

function initEqlTab() {
  renderEqlHistory();
  loadEqlNamespaces().catch(() => {});
  renderEqlTransportNote();
  if (eqlTabInitialized) {
    loadEqlAliases().catch(() => {});
    return;
  }
  eqlTabInitialized = true;
  initEqlAliasesAndCompare();
  const runEql = () => {
    hideEqlSuggest();
    // While live, Run re-subscribes to the current query instead of a one-off fetch.
    if (eqlLiveIsOn()) {
      stopEqlLive({ silent: true });
      startEqlLive();
      return;
    }
    runEqlTabQuery().catch((e) => showOutput(e.message, true));
  };
  $("#eql-run")?.addEventListener("click", runEql);
  $("#eql-run-bottom")?.addEventListener("click", runEql);
  $("#eql-clear")?.addEventListener("click", clearEqlQuery);
  $("#eql-clear-bottom")?.addEventListener("click", clearEqlQuery);
  $("#eql-live-toggle")?.addEventListener("click", toggleEqlLive);
  $("#eql-live-interval")?.addEventListener("change", () => {
    if (!eqlLiveIsOn()) return;
    stopEqlLive({ silent: true });
    startEqlLive();
  });
  window.addEventListener("beforeunload", () => {
    if (eqlLiveIsOn()) stopEqlLive({ silent: true });
  });
  $("#eql-history-clear")?.addEventListener("click", () => {
    localStorage.removeItem(EQL_HISTORY_KEY);
    renderEqlHistory();
  });
  const input = $("#eql-tab-input");
  input?.addEventListener("input", scheduleEqlSuggest);
  input?.addEventListener("focus", () => fetchEqlSuggestions(input?.value || "", input?.selectionStart ?? undefined));
  input?.addEventListener("click", () => scheduleEqlSuggest());
  input?.addEventListener("keyup", (e) => {
    if (e.key === "ArrowLeft" || e.key === "ArrowRight" || e.key === "Home" || e.key === "End") scheduleEqlSuggest();
  });
  input?.addEventListener("keydown", (e) => {
    if (e.key === "Escape") hideEqlSuggest();
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      hideEqlSuggest();
      runEqlTabQuery().catch((err) => showOutput(err.message, true));
      return;
    }
    const suggestHidden = !eqlSuggestItems.length || $("#eql-suggest")?.classList.contains("hidden");
    if (e.key === "Enter" && !e.ctrlKey && !e.metaKey && suggestHidden) {
      e.preventDefault();
      runEqlTabQuery().catch((err) => showOutput(err.message, true));
      return;
    }
    if (suggestHidden) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      eqlSuggestActive = Math.min(eqlSuggestActive + 1, eqlSuggestItems.length - 1);
      highlightEqlSuggest();
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      eqlSuggestActive = Math.max(eqlSuggestActive - 1, 0);
      highlightEqlSuggest();
    } else if (e.key === "Tab" && eqlSuggestItems.length && !$("#eql-suggest")?.classList.contains("hidden")) {
      e.preventDefault();
      const idx = eqlSuggestActive >= 0 ? eqlSuggestActive : 0;
      applyEqlSuggestion(eqlSuggestItems[idx]);
    } else if (e.key === "Enter" && !e.ctrlKey && !e.metaKey && eqlSuggestItems.length && !$("#eql-suggest")?.classList.contains("hidden")) {
      e.preventDefault();
      const idx = eqlSuggestActive >= 0 ? eqlSuggestActive : 0;
      applyEqlSuggestion(eqlSuggestItems[idx]);
    }
  });
  document.addEventListener("click", (e) => {
    if (!e.target.closest?.(".eql-input-wrap")) hideEqlSuggest();
  });
}


const LAYOUT_STORAGE_KEY = "eda-ui-layout-v1";

function loadLayoutPrefs() {
  try {
    const raw = localStorage.getItem(LAYOUT_STORAGE_KEY);
    return raw ? JSON.parse(raw) : {};
  } catch {
    return {};
  }
}

function saveLayoutPrefs(prefs) {
  try {
    localStorage.setItem(LAYOUT_STORAGE_KEY, JSON.stringify({ ...loadLayoutPrefs(), ...prefs }));
  } catch {
    /* ignore */
  }
}

function applyLayoutPrefs() {
  const prefs = loadLayoutPrefs();
  const root = document.documentElement;
  if (prefs.outputWidth) {
    root.style.setProperty("--layout-output-width", `${prefs.outputWidth}px`);
  }
  if (prefs.splitListWidth) {
    root.style.setProperty("--split-list-width", `${prefs.splitListWidth}px`);
  }
  if (prefs.outputCollapsed) {
    document.querySelector(".layout")?.classList.add("output-collapsed");
    document.querySelector(".output")?.classList.add("collapsed");
    $("#toggle-output-panel")?.classList.add("active");
  }
}

function initHorizontalResizer(handle, onResize, onComplete) {
  if (!handle) return;
  let startX = 0;
  let dragging = false;
  const onMove = (e) => {
    if (!dragging) return;
  onResize(e.clientX - startX);
    startX = e.clientX;
  };
  const onUp = () => {
    if (!dragging) return;
    dragging = false;
    handle.classList.remove("dragging");
    document.body.style.cursor = "";
    document.removeEventListener("mousemove", onMove);
    document.removeEventListener("mouseup", onUp);
    onComplete?.();
  };
  handle.addEventListener("mousedown", (e) => {
    e.preventDefault();
    dragging = true;
    startX = e.clientX;
    handle.classList.add("dragging");
    document.body.style.cursor = "col-resize";
    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
  });
}

function initLayoutResizers() {
  applyLayoutPrefs();
  const layout = document.querySelector(".layout");
  const output = document.querySelector(".output");
  const resizer = $("#layout-output-resizer");
  if (resizer && layout && output) {
    initHorizontalResizer(resizer, (delta) => {
      const current = parseInt(getComputedStyle(document.documentElement).getPropertyValue("--layout-output-width"), 10)
        || output.getBoundingClientRect().width;
      const next = Math.min(Math.max(current - delta, 280), Math.floor(window.innerWidth * 0.75));
      document.documentElement.style.setProperty("--layout-output-width", `${next}px`);
    }, () => {
      const w = output.getBoundingClientRect().width;
      saveLayoutPrefs({ outputWidth: Math.round(w) });
    });
  }
  document.querySelectorAll(".split").forEach((split) => {
    if (split.classList.contains("split-resizable")) return;
    const list = split.querySelector(".list-pane");
    const detail = split.querySelector(".detail-pane");
    if (!list || !detail) return;
    split.classList.add("split-resizable");
    const handle = document.createElement("div");
    handle.className = "split-resizer";
    handle.title = "Drag to resize list panel";
    list.after(handle);
    initHorizontalResizer(handle, (delta) => {
      const w = list.getBoundingClientRect().width + delta;
      const max = split.getBoundingClientRect().width * 0.55;
      const next = Math.min(Math.max(w, 180), max);
      document.documentElement.style.setProperty("--split-list-width", `${next}px`);
    }, () => {
      saveLayoutPrefs({ splitListWidth: Math.round(list.getBoundingClientRect().width) });
    });
  });
  const toggleOut = $("#toggle-output-panel");
  if (toggleOut) {
    toggleOut.onclick = () => {
      const collapsed = layout?.classList.toggle("output-collapsed");
      output?.classList.toggle("collapsed", collapsed);
      toggleOut.classList.toggle("active", collapsed);
      saveLayoutPrefs({ outputCollapsed: collapsed });
    };
  }
}

function setChatLayout(isChat) {
  document.querySelector(".layout")?.classList.toggle("chat-active", isChat);
}

document.querySelectorAll(".tab").forEach((tab) => {
  tab.onclick = () => {
    document.querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
    document.querySelectorAll(".panel").forEach((p) => p.classList.remove("active"));
    tab.classList.add("active");
    $(`#panel-${tab.dataset.tab}`).classList.add("active");
    setChatLayout(tab.dataset.tab === "chat");
    if (tab.dataset.tab === "chat") {
      loadChatStatus().catch(() => {});
      ensureMcpPrompts().catch(() => {});
    }
    if (tab.dataset.tab === "transactions" && !cachedTransactions.length) {
      loadTransactionList().catch((e) => showOutput(e.message, true));
    }
    if (tab.dataset.tab === "workflows") loadWorkflows().catch((e) => showOutput(e.message, true));
    if (tab.dataset.tab === "templates") loadVnetTemplates().catch((e) => showOutput(e.message, true));
    if (tab.dataset.tab === "eql") initEqlTab();
    if (tab.dataset.tab === "resources" && !$("#resource-list")?.children.length) {
      loadResources().catch((e) => showOutput(e.message, true));
    }
  };
});

setChatLayout(document.querySelector(".tab.active")?.dataset.tab === "chat");
initLayoutResizers();

$("#refresh-tools").onclick = () => loadTools().catch((e) => showOutput(e.message, true));
$("#refresh-resources").onclick = () => loadResources().catch((e) => showOutput(e.message, true));
$("#refresh-prompts").onclick = () => {
  cachedPromptCatalog = null;
  cachedNamespaces = null;
  suggestedPromptNamespace = "";
  loadPrompts().catch((e) => showOutput(e.message, true));
};
$("#tool-search").oninput = () => loadTools().catch(() => {});

$("#call-tool").onclick = async () => {
  if (!selectedTool) return;
  const callBtn = $("#call-tool");
  try {
    callBtn.disabled = true;
    const { toolName, args } = resolveToolCall();
    showOutput(`Running ${toolName}…`);
    const result = await api("/api/tools/call", {
      method: "POST",
      body: JSON.stringify({ name: toolName, arguments: args }),
    });
    if (result.isError) {
      await showToolOutput(toolName, toolResultErrorText(result), true);
      return;
    }
    await showToolOutput(toolName, result, false);
  } catch (e) {
    showOutput(e.message, true);
  } finally {
    if (callBtn) callBtn.disabled = !selectedTool;
  }
};

$("#read-resource").onclick = () => readResourceUri($("#resource-uri").value);

function highlightEqlSuggest() {
  const box = $("#eql-suggest");
  if (!box) return;
  const items = [...box.querySelectorAll("li")].filter((li) => !li.classList.contains("eql-suggest-hint"));
  items.forEach((li, i) => li.classList.toggle("active", i === eqlSuggestActive));
  const active = items[eqlSuggestActive];
  if (active) active.scrollIntoView({ block: "nearest" });
}


let crCatalogTypes = null;
let cachedNamespaces = null;

let authState = { auth_enabled: false, logged_in: false, user: null };
let loginModalDismissed = false;

function showLoginModal(message = "", force = false) {
  if (loginModalDismissed && !force) return;
  const modal = $("#login-modal");
  const err = $("#login-error");
  if (modal) modal.classList.remove("hidden");
  if (err) {
    if (message) {
      err.textContent = message;
      err.classList.remove("hidden");
    } else {
      err.textContent = "";
      err.classList.add("hidden");
    }
  }
}

function hideLoginModal() {
  loginModalDismissed = true;
  $("#login-modal")?.classList.add("hidden");
}

function updateAuthUI(auth) {
  authState = { ...authState, ...auth };
  const controls = $("#auth-controls");
  const loginBtn = $("#auth-login-btn");
  const userEl = $("#auth-user");
  const keycloakBtn = $("#login-keycloak");
  const passForm = $("#login-password-form");
  const help = $("#login-help");
  if (!auth?.auth_enabled) {
    controls?.classList.add("hidden");
    loginBtn?.classList.add("hidden");
    return;
  }
  const passwordMode = auth.login_mode === "password";
  if (keycloakBtn) keycloakBtn.classList.toggle("hidden", passwordMode);
  if (passForm) passForm.classList.toggle("hidden", !passwordMode);
  if (help) help.textContent = passwordMode
    ? "Sign in with your Keycloak username/password. RBAC is applied per user."
    : "You will be redirected to Keycloak. Your EDA permissions follow your assigned roles.";

  if (auth.logged_in) {
    loginModalDismissed = false;
    controls?.classList.remove("hidden");
    loginBtn?.classList.add("hidden");
    if (userEl) userEl.textContent = auth.user?.username || "signed in";
    hideLoginModal();
    try {
      restoreChatUiIfNeeded(auth);
      restoreEqlTabUiIfNeeded(auth);
    } catch {
      /* ignore */
    }
  } else {
    controls?.classList.add("hidden");
    loginBtn?.classList.remove("hidden");
    if (userEl) userEl.textContent = "";
  }
}


function startKeycloakLogin() {
  loginModalDismissed = false;
  try {
    persistChatUi("force");
  } catch {
    /* ignore */
  }
  if (authState?.login_mode === "password") {
    showLoginModal("", true);
    return;
  }
  window.location.href = "/api/auth/login";
}

$("#auth-login-btn")?.addEventListener("click", () => startKeycloakLogin());
$("#login-keycloak")?.addEventListener("click", (e) => {
  try {
    persistChatUi("force");
  } catch {
    /* ignore */
  }
  // allow default navigation to /api/auth/login
});
$("#login-cancel")?.addEventListener("click", () => hideLoginModal());
$("#login-password-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const username = ($("#login-username")?.value || "").trim();
  const password = ($("#login-password")?.value || "").trim();
  if (!username || !password) {
    showLoginModal("Username and password are required", true);
    return;
  }
  try {
    await api("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    });
    const auth = await loadAuthConfig();
    updateAuthUI(auth || {});
  } catch (err) {
    showLoginModal(err?.message || "Login failed", true);
  }
});
$("#auth-logout")?.addEventListener("click", async () => {
  try {
    await api("/api/auth/logout", { method: "POST" });
    updateAuthUI({ auth_enabled: true, logged_in: false, user: null });
    loginModalDismissed = false;
    showLoginModal("", true);
  } catch (e) {
    showOutput(e.message, true);
  }
});

async function loadAuthConfig() {
  try {
    const res = await fetch("/api/auth/config");
    const auth = await res.json();
    updateAuthUI(auth);
    if (auth.auth_enabled && !auth.logged_in) {
      const loginError = new URLSearchParams(window.location.search).get('login_error');
      showLoginModal(loginError || '', Boolean(loginError));
    }
    return auth;
  } catch {
    return null;
  }
}



const TOOL_FORM_IDS = [
  "generic-tool-form",
  "eql-tool-form",
  "get-eda-resource-tool-form",
  "list-eda-resources-tool-form",
  "list-workflows-tool-form",
  "transactions-tool-form",
  "transaction-detail-tool-form",
];


function setTxnActionButtonsEnabled(enabled) {
  for (const id of ["txn-revert", "txn-restore", "panel-revert-txn", "panel-restore-txn"]) {
    const el = $(id);
    if (el) el.disabled = !enabled;
  }
}

function formatApiError(detail, fallback = "Request failed") {
  if (!detail) return fallback;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((item) => (typeof item === "string" ? item : item?.msg || JSON.stringify(item))).join("; ");
  }
  if (typeof detail === "object") return detail.message || detail.error || JSON.stringify(detail);
  return String(detail);
}

function resolveSelectedTransactionId() {
  const onTransactionsTab = document.querySelector("#panel-transactions")?.classList.contains("active");
  const raw = onTransactionsTab
    ? ($("#panel-txn-detail-id")?.value || selectedTransactionId || $("#txn-detail-id")?.value)
    : ($("#txn-detail-id")?.value || selectedTransactionId || $("#panel-txn-detail-id")?.value);
  const id = Number(raw);
  if (!Number.isFinite(id)) {
    throw new Error("Select a transaction from the list or enter a transaction ID first");
  }
  return id;
}

function showTxnActionFeedback(message, isError = false) {
  const summary = $("#panel-txn-summary");
  if (summary) {
    summary.textContent = message;
    summary.style.color = isError ? "var(--err)" : "var(--text)";
  }
  showOutput(message, isError);
}

async function runTransactionUndo(transactionId, action, opts = {}) {
  const id = (transactionId != null && transactionId !== "" && Number.isFinite(Number(transactionId)))
    ? Number(transactionId)
    : resolveSelectedTransactionId();
  const path = action === "restore" ? "restore" : "revert";
  const label = action === "restore" ? "Restoring" : "Reverting";
  const verb = action === "restore" ? "restore cluster state to" : "revert";
  if (!opts.skipConfirm && !window.confirm(`${label} transaction ${id}? This will ${verb} that commit.`)) {
    return null;
  }
  setTxnActionButtonsEnabled(false);
  showTxnActionFeedback(`${label} transaction ${id}…`);
  try {
    const result = await api(`/api/transactions/${id}/${path}`, {
      method: "POST",
      body: "{}",
    });
    const summary = result.summary || `${label.replace(/ing$/, "ed")} transaction ${id}.`;
    if (opts.showOutput !== false) showTxnActionFeedback(summary, false);
    await loadTransactionList().catch(() => {});
    const followId = result.transaction_id || result.original_transaction_id || id;
    await loadTransactionDetail(followId, { showOutput: false }).catch(() => {});
    return result;
  } finally {
    setTxnActionButtonsEnabled(true);
  }
}



function resetOutputView() {
  const rich = $("#output-rich");
  const toggle = $("#toggle-raw-output");
  rich?.classList.add("hidden");
  rich && (rich.innerHTML = "");
  toggle?.classList.add("hidden");
  output?.classList.remove("hidden");
  showingRawOutput = false;
  lastToolResult = null;
}

function pickPrimaryResultDisplay(result) {
  const tables = result?.formatted_tables || [];
  for (const d of tables) {
    if (!d || d.type === "error" || d.type === "text") continue;
    if (d.type === "cr_list_cards" || d.rows?.length || d.markdown || d.cards?.length) return d;
  }
  for (const entry of mergeResultDisplays(result || {})) {
    const d = entry.display;
    if (!d || d.type === "error" || d.type === "text") continue;
    if (d.type === "cr_list_cards" || d.rows?.length || d.markdown || d.cards?.length) return d;
  }
  return null;
}

function showFormattedResultOutput(result, isError = false) {
  const display = pickPrimaryResultDisplay(result);
  if (display) {
    renderToolOutputDisplay(display, result);
    return;
  }
  const text = result?.summary_note || result?.reply || (typeof result === "string" ? result : "Done.");
  showOutput(text, isError);
}

function showOutput(data, isError = false) {
  if (!output) return;
  resetOutputView();
  const text = typeof data === "string" ? data : JSON.stringify(data, null, 2);
  output.textContent = text;
  output.style.color = isError ? "#f85149" : "#e8eef7";
}

function renderToolOutputDisplay(display, raw, rowFlags = null) {
  const rich = $("#output-rich");
  const toggle = $("#toggle-raw-output");
  if (!rich || !output) return showOutput(raw);

  rich.innerHTML = "";
  if (display?.title) {
    const h = document.createElement("h3");
    h.className = "output-title";
    h.textContent = display.summary ? `${display.title} — ${display.summary}` : display.title;
    rich.appendChild(h);
  }

  const cards = renderResourceCards(display);
  if (cards) {
    rich.appendChild(cards);
  } else {
    const table = renderDisplayTable(display, rowFlags);
    if (table) {
      table.className = "txn-table";
      const wrap = document.createElement("div");
      wrap.className = "output-table-wrap scroll-region";
      wrap.appendChild(table);
      rich.appendChild(wrap);
    } else if (display?.markdown) {
    const prose = document.createElement("div");
    prose.className = display.report ? "chat-prose cr-report" : "chat-prose";
    prose.appendChild(renderDocsMarkdown(display.markdown));
    rich.appendChild(prose);
    } else {
      return showOutput(raw);
    }
  }

  lastToolResult = raw;
  showingRawOutput = false;
  rich.classList.remove("hidden");
  output.classList.add("hidden");
  output.textContent = JSON.stringify(raw, null, 2);
  output.style.color = raw?.isError ? "#f85149" : "#e8eef7";
  toggle?.classList.remove("hidden");
  if (toggle) toggle.textContent = "Show JSON";
}

async function showToolOutput(toolName, result, isError = false) {
  if (isError) {
    showOutput(result, true);
    return;
  }
  // Pretty by default; JSON via toggle.
  try {
    const display = await api("/api/tools/format", {
      method: "POST",
      body: JSON.stringify({ name: toolName, result }),
    });
    if (!display || display.type === "error") {
      // Still stash raw + expose JSON toggle with a minimal pretty summary.
      const fallback = {
        type: "text",
        title: toolName,
        summary: "Result (open Show JSON for raw)",
        markdown: typeof result === "string" ? result : "```json\n" + JSON.stringify(result, null, 2).slice(0, 4000) + "\n```",
      };
      renderToolOutputDisplay(fallback, result);
      return;
    }
    renderToolOutputDisplay(display, result);
  } catch {
    const fallback = {
      type: "text",
      title: toolName,
      summary: "Result",
      markdown: "```json\n" + JSON.stringify(result, null, 2).slice(0, 4000) + "\n```",
    };
    try {
      renderToolOutputDisplay(fallback, result);
    } catch {
      showOutput(result, Boolean(result?.isError));
    }
  }
}

function isSessionExpiredMessage(msg) {
  if (!msg || typeof msg !== "string") return false;
  return (
    /session expired/i.test(msg)
    || /sign in again/i.test(msg)
    || (/keycloak/i.test(msg) && /openid-connect\/token/i.test(msg))
    || (/bad request/i.test(msg) && /openid-connect\/token/i.test(msg))
  );
}

function isSessionExpiredPayload(body, status) {
  const detail = typeof body?.detail === "string" ? body.detail : "";
  const err = typeof body?.error === "string" ? body.error : "";
  const msg = detail || err;
  return Boolean(
    body?.session_expired
    || status === 401
    || isSessionExpiredMessage(msg)
  );
}

async function handleSessionExpired(message) {
  if (!authState.auth_enabled) return;
  const friendly = message || "Session expired. Please sign in again.";
  try {
    persistChatUi("force");
  } catch {
    /* best-effort stash before cookie clear */
  }
  try {
    await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" });
  } catch {
    /* best-effort cookie clear */
  }
  updateAuthUI({ auth_enabled: true, logged_in: false, user: null });
  loginModalDismissed = false;
  showLoginModal(friendly, true);
  const el = $("#status");
  if (el) {
    el.textContent = friendly;
    el.className = "status err";
  }
}

async function api(path, options = {}) {
  const { signal, suppressAuthPrompt = false, ...rest } = options;
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(rest.headers || {}) },
    credentials: "same-origin",
    signal,
    ...rest,
  });
  const body = await res.json().catch(() => ({}));
  if (authState.auth_enabled && isSessionExpiredPayload(body, res.status)) {
    if (!suppressAuthPrompt) {
      handleSessionExpired(body.detail || body.error || "Session expired. Please sign in again.");
    }
    throw new Error("Session expired. Please sign in again.");
  }
  if (res.status === 401 && authState.auth_enabled) {
    if (!suppressAuthPrompt) {
      handleSessionExpired(body.detail || "Login required");
    }
    throw new Error(formatApiError(body.detail, "Login required"));
  }
  if (!res.ok) throw new Error(formatApiError(body.detail, res.statusText));
  return body;
}

async function loadStatus() {
  const el = $("#status");
  try {
    const res = await fetch("/api/status", { credentials: "same-origin" });
    const s = await res.json().catch(() => ({}));
    if (authState.auth_enabled && isSessionExpiredPayload(s, res.status)) {
      if (s.auth) updateAuthUI(s.auth);
      el.textContent = s.error || s.detail || "Login required";
      el.className = "status err";
      return;
    }
    if (s.auth) updateAuthUI(s.auth);
    if (!s.connected) {
      if (authState.auth_enabled && s.error === "Login required") {
        el.textContent = "Login required";
        el.className = "status err";
        return;
      }
      throw new Error(s.error || "Not connected");
    }
    const user = s.auth?.user?.username || s.user;
    el.textContent = user
      ? `Connected · ${s.host} · ${user} · ${s.tool_count} tools`
      : `Connected · ${s.host} · ${s.tool_count} tools`;
    el.className = "status ok";
  } catch (e) {
    if (authState.auth_enabled && isSessionExpiredMessage(e.message || "")) {
      el.textContent = e.message || "Login required";
      el.className = "status err";
      return;
    }
    el.textContent = `Disconnected · ${e.message}`;
    el.className = "status err";
  }
}

function listItemLabel(item) {
  return item.name || item.key || item.title || "???";
}

function renderList(el, items, onClick, getKey) {
  el.innerHTML = "";
  for (const item of items) {
    const li = document.createElement("li");
    li.innerHTML = `<span class="name">${escapeHtml(listItemLabel(item))}</span><span class="desc">${escapeHtml(item.description || item.title || "")}</span>`;
    li.onclick = () => Promise.resolve(onClick(item, li)).catch((e) => showOutput(e.message, true));
    li.dataset.key = getKey(item);
    el.appendChild(li);
  }
}

async function loadTools() {
  const tools = await api("/api/tools");
  const list = $("#tool-list");
  const q = $("#tool-search").value.toLowerCase();
  const filtered = tools.filter((t) => `${t.name} ${t.title || ""} ${t.description || ""}`.toLowerCase().includes(q));
  renderList(list, filtered, (tool, li) => {
    selectedTool = tool;
    list.querySelectorAll("li").forEach((n) => n.classList.remove("active"));
    li.classList.add("active");
    $("#tool-title").textContent = tool.title || tool.name;
    $("#tool-desc").textContent = tool.description || "";
    const schema = tool.inputSchema || {};
    const example = {};
    const props = schema.properties || {};
    for (const [k, v] of Object.entries(props)) {
      if (v.default !== undefined) example[k] = v.default;
      else if (v.type === "string") example[k] = "";
      else if (v.type === "object") example[k] = {};
      else if (v.type === "array") example[k] = [];
    }
    $("#tool-args").value = JSON.stringify(example, null, 2);
    $("#call-tool").disabled = false;
    configureToolWorkspace(tool).catch((e) => showOutput(e.message, true));
  }, (t) => t.name);
}

function selectResourceItem(listEl, li, uri) {
  listEl?.querySelectorAll("li.resource-item").forEach((n) => n.classList.remove("active"));
  li.classList.add("active", "resource-item");
  $("#resource-uri").value = uri;
}

function renderResourceItems(listEl, items, sectionLabel) {
  if (!listEl || !items.length) return;
  const hdr = document.createElement("li");
  hdr.className = "resource-section";
  hdr.innerHTML = `<span class="name">${sectionLabel}</span>`;
  listEl.appendChild(hdr);
  for (const item of items) {
    const li = document.createElement("li");
    li.className = "resource-item";
    li.innerHTML = `<span class="name">${item.title || item.name}</span><span class="desc">${item.description || item.title || ""}</span>`;
    li.onclick = () => selectResourceItem(listEl, li, item.uri);
    li.ondblclick = () => readResourceUri(item.uri);
    listEl.appendChild(li);
  }
}

function extractResourceMarkdown(data) {
  if (data?.markdown) return data.markdown;
  for (const block of data?.contents || []) {
    if (block?.text) return block.text;
  }
  return null;
}

function showResourceOutput(data, isError = false) {
  if (isError) return showOutput(data, true);
  const md = extractResourceMarkdown(data);
  if (md) {
    renderToolOutputDisplay({
      title: data.title || "Resource",
      summary: data.summary || data.url || data.uri || "",
      markdown: md,
    }, data);
    return;
  }
  showOutput(data, false);
}

async function readResourceUri(uri) {
  const readBtn = $("#read-resource");
  const trimmed = (uri || "").trim();
  if (!trimmed) {
    showOutput("URI or URL required", true);
    return;
  }
  if (readBtn) readBtn.disabled = true;
  showOutput(`Reading ${trimmed}…`);
  try {
    const data = await api("/api/resources/read", {
      method: "POST",
      body: JSON.stringify({ uri: trimmed }),
    });
    showResourceOutput(data, false);
  } catch (e) {
    showOutput(e.message, true);
  } finally {
    if (readBtn) readBtn.disabled = false;
  }
}

async function loadResources() {
  const [localData, remoteData] = await Promise.all([
    api("/api/local-resources"),
    api("/api/resources"),
  ]);
  const localList = $("#resource-list");
  const mcpList = $("#mcp-resource-list");
  const mcpDetails = $("#mcp-resources-details");
  if (localList) localList.innerHTML = "";
  if (mcpList) mcpList.innerHTML = "";

  const localItems = (localData.resources || []).map((r) => ({ ...r, kind: "local" }));
  renderResourceItems(localList, localItems, "Bundled docs");

  const mcpItems = (remoteData.resources || []).map((r) => ({ ...r, kind: "mcp" }));
  if (mcpItems.length && mcpList && mcpDetails) {
    mcpDetails.classList.remove("hidden");
    renderResourceItems(mcpList, mcpItems, "From MCP server");
  } else if (mcpDetails) {
    mcpDetails.classList.add("hidden");
  }
}

let cachedPromptCatalog = null;
let cachedWorkflowCatalog = null;
let selectedWorkflowEntry = null;
const PROMPT_NAMESPACE_KEY = "eda_prompt_namespace_v1";
let suggestedPromptNamespace = "";


async function ensureWorkflowCatalog() {
  if (cachedWorkflowCatalog) return cachedWorkflowCatalog;
  cachedWorkflowCatalog = await api("/api/diagnostic-workflows");
  return cachedWorkflowCatalog;
}

function collectWorkflowFormValues() {
  const fields = $("#workflow-wizard-fields");
  const args = {};
  if (!fields) return args;
  fields.querySelectorAll("[data-arg]").forEach((el) => {
    const key = el.dataset.arg;
    if (el.type === "checkbox") {
      if (el.checked) args[key] = true;
      return;
    }
    if (el.multiple) {
      const selected = Array.from(el.selectedOptions).map((o) => o.value).filter(Boolean);
      if (selected.length) args[key] = selected.join(",");
    } else {
      const val = (el.value || "").trim();
      if (val) args[key] = val;
    }
  });
  return args;
}

function syncWorkflowArgsFromWizard() {
  const ta = $("#workflow-args");
  if (ta) ta.value = JSON.stringify(collectWorkflowFormValues(), null, 2);
}

async function buildWorkflowWizardFields(entry) {
  const wrap = $("#workflow-wizard-fields");
  const ta = $("#workflow-args");
  if (!wrap || !entry) return;
  wrap.innerHTML = "";
  const schema = entry.form_schema || entry.arguments || [];
  if (!schema.length) {
    wrap.innerHTML = '<p class="muted">No arguments required.</p>';
    if (ta) ta.value = "{}";
    return;
  }
  await loadPromptNamespaces();
  const nsField = schema.find((f) => f.widget === "namespace" || f.name === "namespace");
  const namespace = resolvePromptNamespace(nsField?.default || "");
  for (const field of schema) {
    await renderFormField(field, wrap, namespace);
    const lastLabel = wrap.lastElementChild;
    if (lastLabel) {
      lastLabel.querySelectorAll("input,select").forEach((inp) => {
        inp.removeEventListener("input", syncPromptArgsFromWizard);
        inp.removeEventListener("change", syncPromptArgsFromWizard);
        inp.addEventListener("input", syncWorkflowArgsFromWizard);
        inp.addEventListener("change", syncWorkflowArgsFromWizard);
      });
    }
  }
  bindPromptNamespaceRefresh(wrap, syncWorkflowArgsFromWizard);
  syncWorkflowArgsFromWizard();
}

function selectWorkflowEntry(entry, li) {
  selectedWorkflowEntry = entry;
  $("#workflow-list")?.querySelectorAll("li").forEach((n) => n.classList.remove("active"));
  if (li) li.classList.add("active");
  $("#workflow-title").textContent = entry.title || listItemLabel(entry);
  const wf = entry.workflow_definition ? ` → ${entry.workflow_definition}` : "";
  $("#workflow-desc").textContent = `${entry.description || ""} (start_workflow${wf})`.trim();
  buildWorkflowWizardFields(entry);
  $("#run-workflow").disabled = false;
  setWorkflowRetrieveEnabled(true);
}



$("#retrieve-workflow-results").onclick = async () => {
  const ctx = lastWorkflowRun || (selectedWorkflowEntry && {
    workflow_definition: selectedWorkflowEntry.workflow_definition || selectedWorkflowEntry.name,
    workflow_key: selectedWorkflowEntry.name,
  });
  await retrieveWorkflowResults(ctx, { maxWaitSec: 15 });
};

function setWorkflowRetrieveEnabled(on) {
  const b = $("#retrieve-workflow-results");
  if (b) b.disabled = !on;
}

$("#run-workflow").onclick = async () => {
  if (!selectedWorkflowEntry) return;
  try {
    syncWorkflowArgsFromWizard();
    const args = collectWorkflowFormValues();
    const defName = selectedWorkflowEntry.workflow_definition || selectedWorkflowEntry.name;
    showOutput(`Running ${defName}…`);
    const result = await api("/api/tools/call", {
      method: "POST",
      body: JSON.stringify({
        name: "start_workflow",
        arguments: { name: defName, arguments: args, dry_run: false },
      }),
    });
    const payload = result?.structuredContent || result;
    if (result?.isError || payload?.executor === false) {
      await showToolOutput("start_workflow", toolResultErrorText(result), true);
      return;
    }
    const runCtx = workflowRunContextFromPayload(payload);
    if (runCtx) rememberWorkflowRun(runCtx);
    workflowPending = null;
    workflowApplied = null;
    await showToolOutput("start_workflow", payload, false);
    if (payload?.formatted_tables?.length || payload?.tool_trace?.length) {
      appendFormattedTables(mergeResultDisplays(payload));
    }
    if (runCtx) appendWorkflowRetrieveButton(runCtx);
    setWorkflowRetrieveEnabled(true);
    showFormattedResultOutput(payload, false);
  } catch (e) {
    showOutput(e.message, true);
  }
};

async function loadWorkflows() {
  const data = await ensureWorkflowCatalog();
  const workflows = (data && data.workflows) ? data.workflows : [];
  renderList($("#workflow-list"), workflows, (entry, li) => {
    selectWorkflowEntry(entry, li);
  }, (w) => w.name);
}


async function ensurePromptCatalog() {
  if (cachedPromptCatalog) return cachedPromptCatalog;
  cachedPromptCatalog = await api("/api/prompts");
  return cachedPromptCatalog;
}

async function loadPromptNamespaces(force = false) {
  if (cachedNamespaces && !force) return cachedNamespaces;
  try {
    const data = await api("/api/namespaces");
    cachedNamespaces = (data && data.namespaces) ? data.namespaces : (Array.isArray(data) ? data : []);
    suggestedPromptNamespace = data?.suggested || "";
  } catch {
    cachedNamespaces = ["eda"];
    suggestedPromptNamespace = "eda";
  }
  return cachedNamespaces;
}

function resolvePromptNamespace(fieldDefault = "") {
  const namespaces = cachedNamespaces || [];
  const saved = localStorage.getItem(PROMPT_NAMESPACE_KEY);
  if (saved && namespaces.includes(saved)) return saved;
  const def = (fieldDefault || "").trim();
  if (def && namespaces.includes(def)) return def;
  if (suggestedPromptNamespace && namespaces.includes(suggestedPromptNamespace)) {
    return suggestedPromptNamespace;
  }
  const lab = namespaces.find((n) => n.startsWith("clab-"));
  if (lab) return lab;
  return namespaces[0] || def || "eda";
}

function rememberPromptNamespace(ns) {
  const val = (ns || "").trim();
  if (val) localStorage.setItem(PROMPT_NAMESPACE_KEY, val);
}


async function loadPromptNodeOptions(namespace) {
  const ns = namespace || resolvePromptNamespace();
  const data = await api(`/api/prompts/options?field=node&namespace=${encodeURIComponent(ns)}`);
  return (data && data.options) ? data.options : [];
}

async function loadPromptFabricOptions(namespace) {
  const ns = namespace || resolvePromptNamespace();
  const data = await api(`/api/prompts/options?field=fabric&namespace=${encodeURIComponent(ns)}`);
  return (data && data.options) ? data.options : [];
}

async function loadPromptVirtualNetworkOptions(namespace) {
  const ns = namespace || resolvePromptNamespace();
  const data = await api(`/api/prompts/options?field=virtualnetwork&namespace=${encodeURIComponent(ns)}`);
  return (data && data.options) ? data.options : [];
}

async function loadIslOptions(namespace) {
  const ns = namespace || resolvePromptNamespace();
  const data = await api(`/api/prompts/options?field=isl&namespace=${encodeURIComponent(ns)}`);
  return (data && data.options) ? data.options : [];
}

function optionSelectHtml(options, { blank = true, blankLabel = "— select —", def = "", multiple = false } = {}) {
  const parts = [];
  if (blank && !multiple) {
    parts.push(`<option value="">${escapeHtml(blankLabel)}</option>`);
  }
  for (const o of options || []) {
    const v = o.value || o.label || o;
    const lbl = o.label || v;
    const sel = !multiple && def && String(v) === String(def) ? " selected" : "";
    parts.push(`<option value="${escapeHtml(String(v))}"${sel}>${escapeHtml(String(lbl))}</option>`);
  }
  return parts.join("");
}

async function refreshPromptNamespaceDependents(container, namespace) {
  if (!container) return;
  const ns = namespace || resolvePromptNamespace();
  const [nodes, fabrics, vnets, isls] = await Promise.all([
    loadPromptNodeOptions(ns),
    loadPromptFabricOptions(ns),
    loadPromptVirtualNetworkOptions(ns),
    loadIslOptions(ns),
  ]);
  container.querySelectorAll('select[data-widget="node"]').forEach((sel) => {
    const current = sel.value;
    sel.innerHTML = optionSelectHtml(nodes, { blankLabel: "— select node —", def: current });
    if (current) sel.value = current;
  });
  container.querySelectorAll('select[data-widget="nodes"]').forEach((sel) => {
    const selected = new Set(Array.from(sel.selectedOptions).map((o) => o.value));
    sel.innerHTML = optionSelectHtml(nodes, { blank: false, multiple: true });
    Array.from(sel.options).forEach((opt) => {
      if (selected.has(opt.value)) opt.selected = true;
    });
  });
  container.querySelectorAll('select[data-widget="fabric"]').forEach((sel) => {
    const current = sel.value;
    sel.innerHTML = optionSelectHtml(fabrics, { blankLabel: "— select fabric —", def: current });
    if (current) sel.value = current;
  });
  container.querySelectorAll('select[data-widget="virtualnetwork"]').forEach((sel) => {
    const current = sel.value;
    sel.innerHTML = optionSelectHtml(vnets, { blankLabel: "— select virtual network —", def: current });
    if (current) sel.value = current;
  });
  container.querySelectorAll('select[data-widget="isl"]').forEach((sel) => {
    const selected = new Set(Array.from(sel.selectedOptions).map((o) => o.value));
    sel.innerHTML = optionSelectHtml(isls, { blank: false, multiple: true });
    Array.from(sel.options).forEach((opt) => {
      if (selected.has(opt.value)) opt.selected = true;
    });
  });
}

function collectFormValues() {
  const fields = $("#prompt-wizard-fields");
  const args = {};
  if (!fields) return args;
  fields.querySelectorAll("[data-arg]").forEach((el) => {
    const key = el.dataset.arg;
    if (el.type === "checkbox") {
      if (el.checked) args[key] = true;
      return;
    }
    if (el.multiple) {
      const selected = Array.from(el.selectedOptions).map((o) => o.value).filter(Boolean);
      if (selected.length) args[key] = selected.join(",");
    } else {
      const val = (el.value || "").trim();
      if (val) args[key] = val;
    }
  });
  return args;
}

function syncPromptArgsFromWizard() {
  const ta = $("#prompt-args");
  if (ta) ta.value = JSON.stringify(collectFormValues(), null, 2);
}

function promptFieldLabel(title, required) {
  return `${escapeHtml(title)}${required ? " <span class=\"required-asterisk\">*</span>" : ""}`;
}

async function renderFormField(field, container, namespace) {
  const label = document.createElement("label");
  const title = field.title || field.name;
  const labelHtml = promptFieldLabel(title, field.required);
  const hint = field.description ? `<span class="field-hint">${escapeHtml(field.description)}</span>` : "";
  const def = field.default != null ? String(field.default) : "";

  if (field.widget === "namespace") {
    const ns = await loadPromptNamespaces();
    const selected = resolvePromptNamespace(def);
    const opts = ns.map((n) => `<option value="${escapeHtml(n)}"${n === selected ? " selected" : ""}>${escapeHtml(n)}</option>`).join("");
    label.innerHTML = `${labelHtml}<select data-arg="${escapeHtml(field.name)}" data-widget="namespace">${opts}</select>${hint}`;
  } else if (field.widget === "select" && field.options) {
    const opts = field.options.map((o) => {
      const v = o.value != null ? o.value : o;
      const lbl = o.label != null ? o.label : o;
      return `<option value="${escapeHtml(String(v))}"${String(v) === def ? " selected" : ""}>${escapeHtml(String(lbl))}</option>`;
    }).join("");
    label.innerHTML = `${labelHtml}<select data-arg="${escapeHtml(field.name)}">${opts}</select>${hint}`;
  } else if (field.widget === "fabric") {
    const fabrics = await loadPromptFabricOptions(namespace);
    label.innerHTML = `${labelHtml}<select data-arg="${escapeHtml(field.name)}" data-widget="fabric">${optionSelectHtml(fabrics, { blankLabel: "— select fabric —", def })}</select>${hint}`;
  } else if (field.widget === "virtualnetwork") {
    const vnets = await loadPromptVirtualNetworkOptions(namespace);
    label.innerHTML = `${labelHtml}<select data-arg="${escapeHtml(field.name)}" data-widget="virtualnetwork">${optionSelectHtml(vnets, { blankLabel: "— select virtual network —", def })}</select>${hint}`;
  } else if (field.widget === "node") {
    const nodes = await loadPromptNodeOptions(namespace);
    label.innerHTML = `${labelHtml}<select data-arg="${escapeHtml(field.name)}" data-widget="node">${optionSelectHtml(nodes, { blankLabel: "— select node —", def })}</select>${hint}`;
  } else if (field.widget === "nodes") {
    const nodes = await loadPromptNodeOptions(namespace);
    label.innerHTML = `${labelHtml}<select data-arg="${escapeHtml(field.name)}" data-widget="nodes" multiple>${optionSelectHtml(nodes, { blank: false, multiple: true })}</select>${hint}`;
  } else if (field.widget === "isl") {
    const isls = await loadIslOptions(namespace);
    label.innerHTML = `${labelHtml}<select data-arg="${escapeHtml(field.name)}" data-widget="isl" multiple>${optionSelectHtml(isls, { blank: false, multiple: true })}</select>${hint}`;
  } else if (field.widget === "checkbox") {
    const checked = def === "true" ? " checked" : "";
    label.innerHTML = `${labelHtml}<input type="checkbox" data-arg="${escapeHtml(field.name)}"${checked} />${hint}`;
  } else if (field.widget === "number") {
    label.innerHTML = `${labelHtml}<input type="number" data-arg="${escapeHtml(field.name)}" value="${escapeHtml(def)}" />${hint}`;
  } else {
    label.innerHTML = `${labelHtml}<input type="text" data-arg="${escapeHtml(field.name)}" value="${escapeHtml(def)}" placeholder="${field.required ? "required" : "optional"}" />${hint}`;
  }
  container.appendChild(label);
  label.querySelectorAll("input,select").forEach((inp) => {
    inp.addEventListener("input", syncPromptArgsFromWizard);
    inp.addEventListener("change", syncPromptArgsFromWizard);
  });
}

function bindPromptNamespaceRefresh(container, syncFn = syncPromptArgsFromWizard) {
  const sel = container?.querySelector('select[data-widget="namespace"]');
  if (!sel || sel.dataset.nsBound === "1") return;
  sel.dataset.nsBound = "1";
  sel.addEventListener("change", async () => {
    rememberPromptNamespace(sel.value);
    await refreshPromptNamespaceDependents(container, sel.value);
    syncFn();
  });
}

async function buildPromptWizardFields(entry) {
  const wrap = $("#prompt-wizard-fields");
  const ta = $("#prompt-args");
  if (!wrap || !entry) return;
  wrap.innerHTML = "";
  const schema = entry.form_schema || entry.arguments || [];
  if (!schema.length) {
    wrap.innerHTML = '<p class="muted">No arguments required.</p>';
    if (ta) ta.value = "{}";
    return;
  }
  await loadPromptNamespaces();
  const nsField = schema.find((f) => f.widget === "namespace" || f.name === "namespace");
  const namespace = resolvePromptNamespace(nsField?.default || "");
  for (const field of schema) {
    await renderFormField(field, wrap, namespace);
  }
  bindPromptNamespaceRefresh(wrap, syncPromptArgsFromWizard);
  syncPromptArgsFromWizard();
}

function selectPromptEntry(entry, li) {
  selectedWizardEntry = entry;
  selectedPrompt = entry;
  $("#prompt-list")?.querySelectorAll("li").forEach((n) => n.classList.remove("active"));
  if (li) li.classList.add("active");
  $("#prompt-title").textContent = entry.title || listItemLabel(entry);
  const mode = entry.run_mode || "run_eda_prompt";
  const wf = entry.workflow_definition ? ` → ${entry.workflow_definition}` : "";
  $("#prompt-desc").textContent = `${entry.description || ""} (${mode}${wf})`.trim();
  buildPromptWizardFields(entry);
  const isWorkflow = mode === "start_workflow";
  $("#preview-prompt")?.classList.toggle("hidden", isWorkflow);
  $("#run-prompt").disabled = false;
  $("#run-prompt").textContent = isWorkflow ? "Run workflow (dry-run)" : "Run prompt";
}

async function loadPrompts() {
  const data = await ensurePromptCatalog();
  const prompts = (data && data.prompts) ? data.prompts : [];
  renderList($("#prompt-list"), prompts, (prompt, li) => {
    selectPromptEntry(prompt, li);
  }, (p) => p.name);
}

$("#run-prompt").onclick = async () => {
  if (!selectedWizardEntry) return;
  try {
    syncPromptArgsFromWizard();
    const args = collectFormValues();
    const mode = selectedWizardEntry.run_mode || "run_eda_prompt";
    if (mode === "start_workflow") {
      const defName = selectedWizardEntry.workflow_definition || selectedWizardEntry.name;
      showOutput(`Running ${defName}…`);
      const result = await api("/api/tools/call", {
        method: "POST",
        body: JSON.stringify({
          name: "start_workflow",
          arguments: { name: defName, arguments: args, dry_run: false },
        }),
      });
      if (result.isError) {
        await showToolOutput("start_workflow", toolResultErrorText(result), true);
        return;
      }
      await showToolOutput("start_workflow", result, false);
    } else {
      showOutput(`Running prompt ${selectedWizardEntry.name}…`);
      const result = await api("/api/tools/call", {
        method: "POST",
        body: JSON.stringify({
          name: "run_eda_prompt",
          arguments: { name: selectedWizardEntry.name, arguments: args },
        }),
      });
      if (result.isError) {
        await showToolOutput("run_eda_prompt", toolResultErrorText(result), true);
        return;
      }
      await showToolOutput("run_eda_prompt", result, false);
    }
  } catch (e) {
    showOutput(e.message, true);
  }
};

$("#preview-prompt").onclick = async () => {
  if (!selectedWizardEntry) return;
  try {
    syncPromptArgsFromWizard();
    const args = collectFormValues();
    showOutput(await api("/api/prompts/get", {
      method: "POST",
      body: JSON.stringify({ name: selectedWizardEntry.name, arguments: args }),
    }), false, "Prompt preview");
  } catch (e) {
    showOutput(e.message, true);
  }
};


$("#refresh-workflows")?.addEventListener("click", () => {
  cachedWorkflowCatalog = null;
  cachedNamespaces = null;
  suggestedPromptNamespace = "";
  loadWorkflows().catch((e) => showOutput(e.message, true));
});

$("#clear-output").onclick = () => {
  resetOutputView();
  output.textContent = "Ready.";
  output.style.color = "#e8eef7";
};

$("#toggle-raw-output")?.addEventListener("click", () => {
  if (!lastToolResult) return;
  showingRawOutput = !showingRawOutput;
  const rich = $("#output-rich");
  const toggle = $("#toggle-raw-output");
  if (showingRawOutput) {
    rich?.classList.add("hidden");
    output?.classList.remove("hidden");
    if (toggle) toggle.textContent = "Show pretty";
  } else {
    rich?.classList.remove("hidden");
    output?.classList.add("hidden");
    if (toggle) toggle.textContent = "Show JSON";
  }
});

initChatPromptAutocomplete();

(async function init() {
  try {
    await loadAuthConfig();
    try {
      restoreChatUiIfNeeded(authState);
      restoreEqlTabUiIfNeeded(authState);
      const savedRun = restoreWorkflowRun();
      if (savedRun) lastWorkflowRun = savedRun;
    } catch {
      /* ignore */
    }
    initEqlTab();
    bindIpPrefixCatalogOnce();
    loadIpPrefixCatalog().catch(() => {});
    await loadStatus();
    await loadChatStatus();
    await Promise.all([loadTools(), loadResources(), loadPrompts()]);
    ensureMcpPrompts().catch(() => {});
  } catch (e) {
    showOutput(e.message, true);
  }
})();

window.addEventListener("beforeunload", () => {
  try {
    persistChatUi("force");
  } catch {
    /* ignore */
  }
});




function scopeEqlToNamespace(eql, namespace) {
  const query = (eql || "").trim();
  const ns = (namespace || "").trim();
  if (!query || !ns) return query;
  const safeNs = ns.replace(/"/g, '\\"');
  const clause = `(.namespace.name = "${safeNs}")`;
  if (!/\bwhere\b/i.test(query)) return `${query} where ${clause}`;
  const openParen = query.match(/\bwhere\b\s*\(/i);
  if (openParen) {
    const insertAt = openParen.index + openParen[0].length;
    return `${query.slice(0, insertAt)}${clause} AND ${query.slice(insertAt)}`;
  }
  return `${query} AND ${clause}`;
}

/** Fill every namespace <select> (Tools tab + EQL tab) from /api/namespaces. */
async function loadEqlNamespaces(force = false) {
  const selects = [$("#eql-namespace"), $("#eql-tab-namespace")].filter(Boolean);
  if (!selects.length) return cachedNamespaces || [];
  if (!cachedNamespaces?.length || force) {
    try {
      const data = await api("/api/namespaces");
      cachedNamespaces = data.namespaces || [];
    } catch {
      cachedNamespaces = cachedNamespaces || [];
    }
  }
  for (const sel of selects) {
    const current = sel.value;
    sel.innerHTML = '<option value="">All namespaces (cluster-wide)</option>';
    for (const name of cachedNamespaces) {
      const opt = document.createElement("option");
      opt.value = name;
      opt.textContent = name;
      sel.appendChild(opt);
    }
    if (current && cachedNamespaces.includes(current)) sel.value = current;
  }
  return cachedNamespaces;
}

async function ensureCrCatalog() {
  if (crCatalogTypes?.length) return crCatalogTypes;
  const data = await api("/api/cr-catalog");
  crCatalogTypes = data.types || [];
  return crCatalogTypes;
}

function crCategoryLabel(group) {
  return (group || "").replace(/_eda_nokia_com$/, "").replace(/_/g, " ");
}

function crPresetFilterId(selectId) {
  return `${String(selectId).replace("#", "")}-filter`;
}

function filterCrTypeSelect(selectId, prefix) {
  const sel = $(selectId);
  const filterEl = $(`#${crPresetFilterId(selectId)}`);
  if (!sel) return;
  const q = (filterEl?.value || "").trim().toLowerCase();
  const selected = sel.value;
  let firstVisible = null;
  for (const og of sel.querySelectorAll("optgroup")) {
    let groupVisible = false;
    for (const opt of og.querySelectorAll("option")) {
      const hay = `${opt.textContent} ${opt.value} ${og.label}`.toLowerCase();
      const show = !q || hay.includes(q);
      opt.hidden = !show;
      if (show) {
        groupVisible = true;
        if (!firstVisible) firstVisible = opt.value;
      }
    }
    og.hidden = !groupVisible;
  }
  const stillVisible = selected && [...sel.options].some((o) => o.value === selected && !o.hidden);
  if (!stillVisible && firstVisible) {
    sel.value = firstVisible;
    applyCrPreset(prefix, sel.value);
  } else if (stillVisible) {
    sel.value = selected;
  }
}

function bindCrTypeSelect(selectId, prefix, preferredKey = "toponode") {
  const sel = $(selectId);
  const filterEl = $(`#${crPresetFilterId(selectId)}`);
  if (!sel || !crCatalogTypes?.length) return;
  const previous = sel.value;
  if (sel.dataset.populated === "1") {
    const keys = crCatalogTypes.map((c) => c.key);
    const pick = previous && keys.includes(previous) ? previous : keys.includes(preferredKey) ? preferredKey : keys[0];
    if (pick) sel.value = pick;
    applyCrPreset(prefix, sel.value);
    filterCrTypeSelect(selectId, prefix);
    return;
  }
  sel.innerHTML = "";
  const byCategory = {};
  for (const cr of crCatalogTypes) {
    const cat = crCategoryLabel(cr.group) || cr.group;
    (byCategory[cat] ||= []).push(cr);
  }
  for (const cat of Object.keys(byCategory).sort((a, b) => a.localeCompare(b))) {
    const og = document.createElement("optgroup");
    og.label = cat;
    for (const cr of byCategory[cat].sort((a, b) => a.label.localeCompare(b.label))) {
      const opt = document.createElement("option");
      opt.value = cr.key;
      opt.textContent = cr.label;
      og.appendChild(opt);
    }
    sel.appendChild(og);
  }
  sel.dataset.populated = "1";
  sel.onchange = () => applyCrPreset(prefix, sel.value);
  if (filterEl && !filterEl.dataset.bound) {
    filterEl.dataset.bound = "1";
    filterEl.addEventListener("input", () => filterCrTypeSelect(selectId, prefix));
  }
  const keys = crCatalogTypes.map((c) => c.key);
  const pick = previous && keys.includes(previous) ? previous : keys.includes(preferredKey) ? preferredKey : keys[0];
  if (pick) sel.value = pick;
  applyCrPreset(prefix, sel.value);
  filterCrTypeSelect(selectId, prefix);
}

function populateCrTypeSelect(selectId, prefix, preferredKey = "toponode") {
  bindCrTypeSelect(selectId, prefix, preferredKey);
}

function applyCrPreset(prefix, key) {
  const preset = crCatalogTypes?.find((c) => c.key === key);
  if (!preset) return;
  const group = $(`#${prefix}-cr-group`);
  const version = $(`#${prefix}-cr-version`);
  const kind = $(`#${prefix}-cr-kind`);
  if (group) group.value = preset.group;
  if (version) version.value = preset.version;
  if (kind) kind.value = preset.kind;
}

function toolResultErrorText(result) {
  if (!result) return "Tool call failed";
  if (typeof result === "string") return result;
  const text = (result.content || [])
    .filter((b) => b.type === "text" && b.text)
    .map((b) => b.text)
    .join("\n");
  return text || "Tool returned an error";
}

function resolveToolCall() {
  if (!selectedTool) throw new Error("Select a tool first");
  const args = buildToolArguments();
  let toolName = selectedTool.name;
  if (toolName === "list-workflows") {
    toolName = "list-eda-resources";
    return {
      toolName,
      args: {
        group: "core_eda_nokia_com",
        version: "v1",
        kind: "workflowdefinition",
        name: "all",
      },
    };
  }
  if (toolName === "get-eda-resource" && activeToolFormId() === "get-eda-resource") {
    const name = ($("#get-cr-name")?.value || "").trim();
    if (!name) {
      toolName = "list-eda-resources";
      return { toolName, args: { ...args, name: "all" } };
    }
  }
  return { toolName, args };
}

function hideAllToolForms() {
  for (const id of TOOL_FORM_IDS) {
    $(`#${id}`)?.classList.add("hidden");
  }
}

function activeToolFormId() {
  if (!$("#generic-tool-form")?.classList.contains("hidden")) return "generic";
  if (!$("#eql-tool-form")?.classList.contains("hidden")) return "eql";
  if (!$("#get-eda-resource-tool-form")?.classList.contains("hidden")) return "get-eda-resource";
  if (!$("#list-eda-resources-tool-form")?.classList.contains("hidden")) return "list-eda-resources";
  if (!$("#list-workflows-tool-form")?.classList.contains("hidden")) return "list-workflows";
  return "none";
}

function buildToolArguments() {
  const form = activeToolFormId();
  if (form === "eql") {
    const eql = ($("#eql-query")?.value || "").trim();
    if (!eql) throw new Error("EQL query is required");
    const namespace = ($("#eql-namespace")?.value || "").trim();
    const scoped = scopeEqlToNamespace(eql, namespace);
    return { eql: scoped, preserve_fields: eqlUserPreserveFields(eql) };
  }
  if (form === "get-eda-resource") {
    const name = ($("#get-cr-name")?.value || "").trim();
    const group = ($("#get-cr-group")?.value || "").trim();
    const version = ($("#get-cr-version")?.value || "").trim();
    const kind = ($("#get-cr-kind")?.value || "").trim();
    if (!group || !version || !kind) throw new Error("Group, version, and kind are required");
    const out = { group, version, kind };
    if (name) out.name = name;
    return out;
  }
  if (form === "list-workflows") {
    return {
      group: "core_eda_nokia_com",
      version: "v1",
      kind: "workflowdefinition",
      name: "all",
    };
  }
  if (form === "list-eda-resources") {
    const name = ($("#list-cr-name")?.value || "").trim() || "all";
    const group = ($("#list-cr-group")?.value || "").trim();
    const version = ($("#list-cr-version")?.value || "").trim();
    const kind = ($("#list-cr-kind")?.value || "").trim();
    if (!group || !version || !kind) throw new Error("Group, version, and kind are required");
    return { group, version, kind, name };
  }
  if (form === "generic") {
    return JSON.parse($("#tool-args")?.value || "{}");
  }
  throw new Error("No tool form active");
}

async function configureToolWorkspace(tool) {
  hideAllToolForms();
  const callBtn = $("#call-tool");
  callBtn?.classList.remove("hidden");

  if (tool.name === "get-transactions") {
    $("#transactions-tool-form")?.classList.remove("hidden");
    $("#transaction-detail-tool-form")?.classList.remove("hidden");
    callBtn?.classList.add("hidden");
    if (selectedTransactionId) $("#txn-detail-id").value = selectedTransactionId;
    if (!cachedTransactions.length) loadTransactionList().catch((e) => showOutput(e.message, true));
    return;
  }
  if (tool.name === "trans-get-result-execution-v3") {
    $("#transaction-detail-tool-form")?.classList.remove("hidden");
    callBtn?.classList.add("hidden");
    if (selectedTransactionId) $("#txn-detail-id").value = selectedTransactionId;
    return;
  }

  if (tool.name === "eql") {
    if (callBtn) callBtn.textContent = "Query";
    $("#eql-tool-form")?.classList.remove("hidden");
    const eqlInput = $("#eql-query");
    if (eqlInput && !eqlInput.value.trim()) eqlInput.value = EQL_EXAMPLE;
    await loadEqlNamespaces().catch(() => {});
  } else if (callBtn) {
    callBtn.textContent = "Run tool";
  }
  if (tool.name === "list-workflows") {
    $("#list-workflows-tool-form")?.classList.remove("hidden");
  } else if (tool.name === "get-eda-resource") {
    $("#get-eda-resource-tool-form")?.classList.remove("hidden");
    await ensureCrCatalog();
    populateCrTypeSelect("#get-cr-preset", "get", "toponode");
  } else if (tool.name === "list-eda-resources") {
    $("#list-eda-resources-tool-form")?.classList.remove("hidden");
    await ensureCrCatalog();
    populateCrTypeSelect("#list-cr-preset", "list", "toponode");
    const listName = $("#list-cr-name");
    if (listName && !listName.value.trim()) listName.value = "all";
  } else {
    $("#generic-tool-form")?.classList.remove("hidden");
  }
}


function formatDryRun(value) {
  if (value === true) return "yes";
  if (value === false) return "no";
  return "—";
}

function mergeTransactionSummary(cached, detail) {
  const sc = detail?.structuredContent || detail || {};
  const nested = sc.summary && typeof sc.summary === "object" ? sc.summary : {};
  return {
    ...(cached || {}),
    ...nested,
    transactionId: cached?.transactionId ?? sc.transactionId ?? nested.transactionId,
    state: sc.state ?? nested.state ?? cached?.state,
    success: sc.success ?? nested.success ?? cached?.success,
    dryRun: sc.dryRun ?? nested.dryRun ?? cached?.dryRun,
    username: sc.username ?? nested.username ?? cached?.username,
    completionTime: sc.completionTime ?? nested.completionTime ?? cached?.completionTime,
    description: sc.description ?? nested.description ?? cached?.description,
    commitHash: sc.commitHash ?? nested.commitHash ?? cached?.commitHash,
  };
}

function txnRowHtml(row, activeId) {
  const success = row.success === true ? "yes" : row.success === false ? "no" : "—";
  const stateClass = (row.state || "").toLowerCase().includes("fail") ? "txn-state-failed" : "txn-state-complete";
  const active = String(row.transactionId) === String(activeId) ? "active" : "";
  return `<tr class="${active}">
    <td class="txn-id">${row.transactionId}</td>
    <td class="${stateClass}">${row.state || "—"}</td>
    <td>${success}</td>
    <td>${formatDryRun(row.dryRun)}</td>
    <td>${row.description || "—"}</td>
    <td>${row.username || "—"}</td>
    <td>${row.completionTime ? new Date(row.completionTime).toLocaleString() : "—"}</td>
  </tr>`;
}

function renderTransactionRows(rows, tbodySelector = "#txn-rows") {
  const tbody = $(tbodySelector);
  tbody.innerHTML = "";
  for (const row of rows) {
    tbody.insertAdjacentHTML("beforeend", txnRowHtml(row, selectedTransactionId));
    const tr = tbody.lastElementChild;
    tr.onclick = () => selectTransaction(row.transactionId, tr, tbodySelector);
  }
  if (tbodySelector === "#panel-txn-rows") {
    renderTransactionRows(rows, "#txn-rows");
  } else if (tbodySelector === "#txn-rows" && $("#panel-txn-rows")) {
    const panelBody = $("#panel-txn-rows");
    panelBody.innerHTML = "";
    for (const row of rows) {
      panelBody.insertAdjacentHTML("beforeend", txnRowHtml(row, selectedTransactionId));
      panelBody.lastElementChild.onclick = () => selectTransaction(row.transactionId, panelBody.lastElementChild, "#panel-txn-rows");
    }
  }
}

function filterTransactions(source = "tools") {
  const input = source === "panel" ? $("#panel-txn-filter") : $("#txn-filter");
  const q = (input?.value || "").toLowerCase().trim();
  const rows = !q ? cachedTransactions : cachedTransactions.filter((row) =>
    `${row.transactionId} ${row.state || ""} ${row.description || ""} ${row.username || ""} ${formatDryRun(row.dryRun)}`.toLowerCase().includes(q)
  );
  renderTransactionRows(rows, source === "panel" ? "#panel-txn-rows" : "#txn-rows");
}

async function loadTransactionList() {
  const data = await api("/api/transactions");
  cachedTransactions = data.transactions || [];
  renderTransactionRows(cachedTransactions);
  showOutput({ message: `Loaded ${data.count} transactions`, latest: cachedTransactions.slice(0, 5) });
}

function renderTransactionSummary(row) {
  if (!row) return "Select a transaction from the list or enter an ID.";
  return [
    `ID: ${row.transactionId}`,
    `State: ${row.state || "—"}`,
    `Success: ${row.success}`,
    `User: ${row.username || "—"}`,
    `Completed: ${row.completionTime || "—"}`,
    `Dry run: ${formatDryRun(row?.dryRun)}`,
    `Description: ${row.description || "—"}`,
    row.commitHash ? `Commit: ${row.commitHash}` : null,
  ].filter(Boolean).join("\n");
}

async function loadTransactionDetail(transactionId, opts = {}) {
  const id = Number(transactionId);
  if (!Number.isFinite(id)) throw new Error("Enter a valid numeric transaction ID");
  selectedTransactionId = String(id);
  if ($("#txn-detail-id")) $("#txn-detail-id").value = id;
  if ($("#panel-txn-detail-id")) $("#panel-txn-detail-id").value = id;
  if ($("#panel-txn-title")) $("#panel-txn-title").textContent = `Transaction ${id}`;
  if ($("#panel-copy-txn-id")) $("#panel-copy-txn-id").disabled = false;
  setTxnActionButtonsEnabled(true);
  filterTransactions("tools");
  filterTransactions("panel");

  const summary = cachedTransactions.find((r) => String(r.transactionId) === String(id));

  const detail = await api(`/api/transactions/${id}`);
  const mergedSummary = mergeTransactionSummary(summary, detail);
  if ($("#panel-txn-summary")) $("#panel-txn-summary").textContent = renderTransactionSummary(mergedSummary);
  if ($("#panel-txn-detail")) {
    $("#panel-txn-detail").textContent = JSON.stringify(detail.structuredContent || detail, null, 2);
  }
  if (opts.showOutput !== false) showOutput(detail);
  return detail;
}

async function selectTransaction(transactionId, rowEl, tbodySelector = "#txn-rows") {
  selectedTransactionId = String(transactionId);
  setTxnActionButtonsEnabled(true);
  if ($("#txn-detail-id")) $("#txn-detail-id").value = transactionId;
  if ($("#panel-txn-detail-id")) $("#panel-txn-detail-id").value = transactionId;
  document.querySelectorAll("#txn-rows tr, #panel-txn-rows tr").forEach((tr) => tr.classList.remove("active"));
  if (rowEl) rowEl.classList.add("active");
  const mirror = tbodySelector === "#panel-txn-rows" ? "#txn-rows" : "#panel-txn-rows";
  const mirrorRows = $(mirror)?.querySelectorAll("tr") || [];
  mirrorRows.forEach((tr) => {
    if (tr.querySelector(".txn-id")?.textContent === String(transactionId)) tr.classList.add("active");
  });
  await loadTransactionDetail(transactionId);
}

$("#load-transactions")?.addEventListener("click", () => loadTransactionList().catch((e) => showOutput(e.message, true)));
$("#txn-filter")?.addEventListener("input", filterTransactions);
$("#load-transaction-detail")?.addEventListener("click", () => {
  loadTransactionDetail($("#txn-detail-id").value).catch((e) => showOutput(e.message, true));
});
$("#txn-detail-id")?.addEventListener("keydown", (e) => {
  if (e.key === "Enter") $("#load-transaction-detail").click();
});


$("#panel-load-transactions")?.addEventListener("click", () => loadTransactionList().catch((e) => showOutput(e.message, true)));
$("#panel-txn-filter")?.addEventListener("input", () => filterTransactions("panel"));
$("#panel-load-txn-detail")?.addEventListener("click", () => {
  loadTransactionDetail($("#panel-txn-detail-id").value, { showOutput: true }).catch((e) => showOutput(e.message, true));
});
$("#panel-txn-detail-id")?.addEventListener("keydown", (e) => {
  if (e.key === "Enter") $("#panel-load-txn-detail").click();
});

$("#txn-revert")?.addEventListener("click", (ev) => {
  ev.preventDefault();
  runTransactionUndo(null, "revert").catch((e) => showTxnActionFeedback(e.message, true));
});
$("#txn-restore")?.addEventListener("click", () => {
  runTransactionUndo(null, "restore").catch((e) => showTxnActionFeedback(e.message, true));
});
$("#panel-revert-txn")?.addEventListener("click", (ev) => {
  ev.preventDefault();
  runTransactionUndo(null, "revert").catch((e) => showTxnActionFeedback(e.message, true));
});
$("#panel-restore-txn")?.addEventListener("click", () => {
  runTransactionUndo(null, "restore").catch((e) => showTxnActionFeedback(e.message, true));
});

$("#panel-copy-txn-id")?.addEventListener("click", async () => {
  if (!selectedTransactionId) return;
  await navigator.clipboard.writeText(selectedTransactionId);
  showOutput({ copied: selectedTransactionId });
});

// --- Chat ---
let chatHistory = [];
let workflowPending = null;
let workflowApplied = null;

function sanitizeWorkflowChatState() {
  if (workflowPending === true || workflowPending === false || workflowPending == null) {
    if (workflowPending !== null && typeof workflowPending !== "object") workflowPending = null;
  }
  if (workflowApplied === true || workflowApplied === false) {
    workflowApplied = null;
  }
  if (workflowPending != null && typeof workflowPending !== "object") workflowPending = null;
  if (workflowApplied != null && typeof workflowApplied !== "object") workflowApplied = null;
}

let lastWorkflowRun = null;

function persistWorkflowRun(ctx) {
  if (!ctx || typeof ctx !== "object") return;
  try {
    localStorage.setItem(WORKFLOW_RUN_PERSIST_KEY, JSON.stringify(ctx));
  } catch (_) {
    /* ignore quota / private mode */
  }
}

function restoreWorkflowRun() {
  try {
    const raw = localStorage.getItem(WORKFLOW_RUN_PERSIST_KEY);
    if (!raw) return null;
    const ctx = JSON.parse(raw);
    return ctx && typeof ctx === "object" ? ctx : null;
  } catch (_) {
    return null;
  }
}

function rememberWorkflowRun(ctx) {
  if (!ctx || typeof ctx !== "object") return;
  lastWorkflowRun = { ...ctx };
  persistWorkflowRun(lastWorkflowRun);
}

function workflowRunContextFromPayload(payload) {
  if (!payload || typeof payload !== "object") return null;
  const ctx = payload.workflow_run_context;
  if (ctx && typeof ctx === "object" && (ctx.workflow_name || ctx.workflow_key || ctx.workflow_definition)) {
    return { ...ctx };
  }
  const outcome = payload.outcome;
  if (outcome && typeof outcome === "object") {
    const wfCr = outcome.workflow_cr;
    const meta = wfCr?.metadata || {};
    const spec = wfCr?.spec || {};
    const name = meta.name || outcome.workflow_name;
    if (name) {
      return {
        workflow_name: name,
        workflow_key: outcome.workflow_key || spec.type || "",
        workflow_definition: outcome.workflow_definition || spec.type || "",
        namespace: meta.namespace || null,
      };
    }
  }
  return null;
}

async function retrieveWorkflowResults(ctx, opts = {}) {
  const context = ctx || lastWorkflowRun;
  if (!context || !context.workflow_name && !context.workflow_key && !context.workflow_definition) {
    showOutput("No workflow run context — run a workflow first.", true);
    return null;
  }
  const maxWait = opts.maxWaitSec ?? 15;
  showOutput(`Retrieving diagnostic results for ${context.workflow_name || context.workflow_definition || context.workflow_key}…`);
  try {
    const result = await api("/api/workflows/retrieve-results", {
      method: "POST",
      body: JSON.stringify({
        workflow_name: context.workflow_name || null,
        workflow_key: context.workflow_key || null,
        workflow_definition: context.workflow_definition || null,
        namespace: context.namespace || null,
        max_wait_sec: maxWait,
      }),
    });
    if (result?.workflow_run_context) rememberWorkflowRun(result.workflow_run_context);
    if (result?.formatted_tables?.length || result?.tool_trace?.length) {
      appendFormattedTables(mergeResultDisplays(result));
    }
    if (result?.reply) appendRichBubble("assistant", result.reply);
    showFormattedResultOutput(result, !result?.ok);
    return result;
  } catch (e) {
    showOutput(e.message, true);
    return null;
  }
}

function appendWorkflowRetrieveButton(ctx, mount) {
  const context = ctx || lastWorkflowRun;
  if (!context || (!context.workflow_name && !context.workflow_key && !context.workflow_definition)) return;
  const box = mount || $("#chat-messages");
  if (!box) return;
  const wrap = document.createElement("div");
  wrap.className = "workflow-retrieve-wrap chat-action-row";
  const label = context.workflow_name || context.workflow_definition || context.workflow_key;
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "btn secondary small";
  btn.textContent = `Get diagnostic results (${label})`;
  btn.onclick = () => retrieveWorkflowResults(context).catch(() => {});
  wrap.appendChild(btn);
  const btnQuick = document.createElement("button");
  btnQuick.type = "button";
  btnQuick.className = "btn ghost small";
  btnQuick.textContent = "Check now (no wait)";
  btnQuick.onclick = () => retrieveWorkflowResults(context, { maxWaitSec: 0 }).catch(() => {});
  wrap.appendChild(btnQuick);
  box.appendChild(wrap);
  box.scrollTop = box.scrollHeight;
}


/** Persist chat transcript across session expiry / Keycloak re-login (not tokens). */
const CHAT_PERSIST_KEY = "eda_chat_persist_v1";
const WORKFLOW_RUN_PERSIST_KEY = "eda_workflow_run_v1";
const CHAT_PERSIST_MAX_HTML = 1_500_000; // ~1.5MB safety cap
const EQL_TAB_PERSIST_KEY = "eda_eql_tab_persist_v1";
let chatPersistTimer = null;

function chatPersistUserKey(auth) {
  const a = auth || authState;
  return (a?.user?.username || a?.user?.preferred_username || "").trim() || "anon";
}

function schedulePersistChatUi(delayMs = 250) {
  clearTimeout(chatPersistTimer);
  chatPersistTimer = setTimeout(() => {
    try {
      persistChatUi();
    } catch (_) {
      /* ignore quota / private mode */
    }
  }, delayMs);
}

function persistChatUi(reason) {
  const box = $("#chat-messages");
  if (!box) return;
  const html = box.innerHTML || "";
  // Skip empty / welcome-only saves that would clobber a richer stash during early init
  const msgCount = Array.isArray(chatHistory) ? chatHistory.length : 0;
  const hasRealTurns = msgCount > 0 || box.querySelectorAll(".chat-bubble.user, .chat-bubble.data-view, .chat-eql-turn").length > 0;
  if (!hasRealTurns && reason !== "force") return;

  const safeMessages = (chatHistory || [])
    .filter((m) => m && (m.role === "user" || m.role === "assistant") && typeof m.content === "string")
    .map((m) => ({ role: m.role, content: m.content.slice(0, 20000) }))
    .slice(-80);

  const payload = {
    v: 1,
    savedAt: Date.now(),
    userKey: chatPersistUserKey(),
    messages: safeMessages,
    html: html.length > CHAT_PERSIST_MAX_HTML ? html.slice(0, CHAT_PERSIST_MAX_HTML) : html,
    // Workflow form state can help continuity; never includes tokens
    workflowPending: workflowPending || null,
    workflowApplied: workflowApplied || null,
  };
  localStorage.setItem(CHAT_PERSIST_KEY, JSON.stringify(payload));
  persistEqlTabUi();
}

function persistEqlTabUi() {
  const input = $("#eql-tab-input");
  const results = $("#eql-results");
  const ns = $("#eql-tab-namespace") || $("#eql-namespace");
  if (!input && !results) return;
  const query = (input?.value || "").trim();
  const resultHtml = results && !results.classList.contains("hidden") ? (results.innerHTML || "") : "";
  if (!query && !resultHtml) return;
  const payload = {
    v: 1,
    savedAt: Date.now(),
    userKey: chatPersistUserKey(),
    query: query.slice(0, 20000),
    namespace: (ns?.value || "").trim(),
    resultHtml: resultHtml.length > CHAT_PERSIST_MAX_HTML ? resultHtml.slice(0, CHAT_PERSIST_MAX_HTML) : resultHtml,
  };
  try {
    localStorage.setItem(EQL_TAB_PERSIST_KEY, JSON.stringify(payload));
  } catch (_) {
    /* ignore */
  }
}

function loadPersistedChatPayload() {
  try {
    const raw = localStorage.getItem(CHAT_PERSIST_KEY);
    if (!raw) return null;
    const data = JSON.parse(raw);
    if (!data || data.v !== 1) return null;
    return data;
  } catch {
    return null;
  }
}

function clearPersistedChatUi() {
  try {
    localStorage.removeItem(CHAT_PERSIST_KEY);
  } catch (_) {
    /* ignore */
  }
  try {
    localStorage.removeItem(EQL_TAB_PERSIST_KEY);
  } catch (_) {
    /* ignore */
  }
}

function restoreChatUiIfNeeded(auth) {
  const data = loadPersistedChatPayload();
  if (!data) return false;
  const current = chatPersistUserKey(auth);
  // Allow anon→user after re-login, or same user; block different user
  if (data.userKey && data.userKey !== "anon" && current !== "anon" && data.userKey !== current) {
    return false;
  }
  const box = $("#chat-messages");
  if (!box) return false;
  const alreadyHasUserTurns = box.querySelectorAll(".chat-bubble.user").length > 0 || (chatHistory?.length > 0);
  if (alreadyHasUserTurns) return false;

  if (Array.isArray(data.messages) && data.messages.length) {
    chatHistory = data.messages
      .filter((m) => m && (m.role === "user" || m.role === "assistant") && typeof m.content === "string")
      .map((m) => ({ role: m.role, content: String(m.content) }));
  }
  if (data.workflowPending !== undefined) workflowPending = data.workflowPending;
  if (data.workflowApplied !== undefined) workflowApplied = data.workflowApplied;
  sanitizeWorkflowChatState();
  if (typeof data.html === "string" && data.html.trim()) {
    box.innerHTML = data.html;
    // Strip ephemeral thinking bubbles left mid-request
    box.querySelectorAll(".chat-bubble.thinking").forEach((el) => el.remove());
    box.scrollTop = box.scrollHeight;
  } else if (chatHistory.length) {
    // Fallback: rebuild plain transcript
    box.innerHTML = "";
    for (const m of chatHistory) {
      appendChatBubble(m.role, m.content);
    }
  }
  // Re-key stash to current user after successful restore
  if (current !== "anon" && data.userKey !== current) {
    schedulePersistChatUi(0);
  }
  return true;
}

function restoreEqlTabUiIfNeeded(auth) {
  let data;
  try {
    data = JSON.parse(localStorage.getItem(EQL_TAB_PERSIST_KEY) || "null");
  } catch {
    return false;
  }
  if (!data || data.v !== 1) return false;
  const current = chatPersistUserKey(auth);
  if (data.userKey && data.userKey !== "anon" && current !== "anon" && data.userKey !== current) {
    return false;
  }
  const input = $("#eql-tab-input");
  if (input && data.query && !input.value.trim()) {
    input.value = data.query;
  }
  const ns = $("#eql-tab-namespace") || $("#eql-namespace");
  if (ns && data.namespace != null && data.namespace !== "") {
    ns.value = data.namespace;
  }
  const results = $("#eql-results");
  if (results && data.resultHtml && results.classList.contains("hidden")) {
    results.innerHTML = data.resultHtml;
    results.classList.remove("hidden");
  }
  return true;
}

const FALLBACK_MCP_PROMPTS = [
  { name: "deploy-fabric", description: "Deploy a new EDA Fabric", arguments: [
    { name: "fabric_name", required: true }, { name: "fabric_namespace", required: true },
  ]},
  { name: "create-fabric", description: "Create a new fabric", arguments: [
    { name: "fabric_name", required: false }, { name: "fabric_namespace", required: false },
    { name: "underlay_protocol", required: false }, { name: "overlay_protocol", required: false },
  ]},
  { name: "rotate-node-certificate", description: "Rotate node certificate", arguments: [
    { name: "node_name", required: false }, { name: "namespace", required: false },
  ]},
];
let cachedMcpPrompts = [];
let promptSuggestIndex = -1;
const promptFormSchemaCache = new Map();

function mergePromptCatalog(live) {
  const byName = new Map(FALLBACK_MCP_PROMPTS.map((p) => [p.name, { ...p, arguments: [...(p.arguments || [])] }]));
  for (const p of live || []) {
    const prev = byName.get(p.name) || { name: p.name, arguments: [] };
    const runMode = p._runMode || p.run_mode;
    const wfDef = p._workflowDefinition || p.workflow_definition;
    byName.set(p.name, {
      ...prev,
      ...p,
      _runMode: runMode || prev._runMode || prev.run_mode,
      _workflowDefinition: wfDef || prev._workflowDefinition || prev.workflow_definition,
      arguments: (p.arguments && p.arguments.length) ? p.arguments : (prev.arguments || []),
    });
  }
  return [...byName.values()];
}


function promptCatalogEntryToAutocomplete(entry) {
  const schema = entry.form_schema || entry.arguments || [];
  const args = (entry.arguments && entry.arguments.length)
    ? entry.arguments
    : schema.map((f) => ({
        name: f.name,
        required: !!f.required,
        description: f.description || f.title || "",
      }));
  return {
    name: entry.name,
    description: entry.description || entry.title || "",
    arguments: args,
    _workflowDefinition: entry.workflow_definition,
    _runMode: entry.run_mode,
    _source: entry.source || "mcp-prompt",
  };
}


async function loadPromptFormSchema(promptName) {
  const key = (promptName || "").toLowerCase();
  if (!key) return [];
  if (promptFormSchemaCache.has(key)) return promptFormSchemaCache.get(key);
  try {
    const data = await api(`/api/prompts/form-schema?name=${encodeURIComponent(key)}`);
    const schema = data.form_schema || data.arguments || [];
    promptFormSchemaCache.set(key, schema);
    return schema;
  } catch (_) {
    promptFormSchemaCache.set(key, []);
    return [];
  }
}

function schemaToPromptArguments(schema) {
  return (schema || []).map((f) => ({
    name: f.name,
    required: !!f.required,
    description: f.description || f.title || "",
    widget: f.widget,
    default: f.default,
  })).filter((a) => a.name && a.name !== "name" && a.name !== "labels" && a.name !== "annotations");
}

async function ensurePromptArguments(prompt) {
  if (!prompt) return [];
  if (prompt.arguments && prompt.arguments.length) return prompt.arguments;
  const schema = await loadPromptFormSchema(prompt.name);
  const args = schemaToPromptArguments(schema);
  if (args.length) prompt.arguments = args;
  return args;
}

function filterRunnablePromptSuggestions(query) {
  const q = (query || "").toLowerCase();
  const byName = new Map();
  const add = (p) => {
    const name = (p?.name || "").toLowerCase();
    if (!name) return;
    const desc = (p.description || "").toLowerCase();
    if (q && !name.includes(q) && !name.replace(/-/g, " ").includes(q) && !desc.includes(q)) return;
    if (!byName.has(name)) byName.set(name, p);
  };
  for (const p of cachedMcpPrompts) add(p);
  for (const p of diagnosticAutocompleteEntries()) add(p);
  return [...byName.values()];
}

function matchBareDiagnosticCommand(body) {
  const text = (body || "").trimStart();
  if (!text) return null;
  const lower = text.toLowerCase();
  const entries = diagnosticAutocompleteEntries();
  let best = null;
  for (const entry of entries) {
    const n = (entry.name || "").toLowerCase();
    if (!n) continue;
    if (lower === n || lower.startsWith(n + " ") || lower.startsWith(n + "\t")) {
      if (!best || n.length > best.key.length) best = { key: n, entry, keyLen: n.length };
    }
  }
  for (const [alias, key] of DIAGNOSTIC_CHAT_ALIASES) {
    const norm = alias.toLowerCase();
    if (lower === norm || lower.startsWith(norm + " ") || lower.startsWith(norm + "\t")) {
      const entry = entries.find((e) => (e.name || "").toLowerCase() === key)
        || { name: key, arguments: [], _runMode: "start_workflow" };
      if (!best || norm.length > best.key.length) best = { key, entry, keyLen: norm.length };
    }
  }
  if (!best) return null;
  const remainder = text.slice(best.keyLen).trimStart();
  return { promptName: best.key, prompt: best.entry, remainder, keyLen: best.keyLen };
}

function getBareDiagnosticArgsState(text, cursor) {
  const before = text.slice(0, cursor);
  if (/(?:^|\s)run(?:\s+prompt)?\s/i.test(before)) return null;
  let q = before.trimStart();
  const leading = before.length - q.length;
  q = q.replace(/^(?:please\s+)?(?:run|execute|start|trigger|do|perform)\s+(?:the\s+)?(?:diagnostic\s+)?(?:workflow\s+)?/i, "").trimStart();
  const bodyStart = leading + (before.slice(leading).length - q.length);
  const matched = matchBareDiagnosticCommand(q);
  if (!matched) return null;
  const argsBeforeCursor = matched.remainder;
  const used = getUsedPromptArgs(argsBeforeCursor);
  const tail = argsBeforeCursor.match(/(?:^|[,\s])([^\s,]*)$/)?.[1] || "";
  let argPartial = tail.replace(/=+$/, "").toLowerCase();
  if (tail.includes("=") || used.has(argPartial)) argPartial = "";
  const replaceStart = bodyStart + matched.keyLen + (q.length - matched.remainder.length - matched.keyLen);
  const tailStart = cursor - tail.length;
  return {
    phase: "args",
    promptName: matched.promptName,
    prompt: matched.prompt,
    used,
    argPartial,
    replaceStart: Math.max(bodyStart + matched.keyLen, tailStart),
    replaceEnd: cursor,
  };
}

async function refreshChatWorkflowArgsPanel() {
  const panel = $("#chat-workflow-args");
  const chips = $("#chat-workflow-args-chips");
  const title = $("#chat-workflow-args-title");
  const input = $("#chat-input");
  if (!panel || !chips || !input) return;
  const cursor = input.selectionStart ?? input.value.length;
  let promptName = null;
  const runSt = getRunCommandState(input.value, cursor);
  if (runSt?.phase === "args" && runSt.promptName) {
    promptName = runSt.promptName;
  } else {
    const bare = getBareDiagnosticArgsState(input.value, cursor);
    if (bare?.promptName) promptName = bare.promptName;
  }
  if (!promptName) {
    panel.classList.add("hidden");
    chips.innerHTML = "";
    return;
  }
  const prompt = getPromptByName(promptName) || { name: promptName, arguments: [] };
  const args = await ensurePromptArguments(prompt);
  if (!args.length) {
    panel.classList.add("hidden");
    chips.innerHTML = "";
    return;
  }
  const used = getUsedPromptArgs(
    runSt?.phase === "args"
      ? getArgsTextBeforeCursor(input.value, cursor, promptName)
      : (getBareDiagnosticArgsState(input.value, cursor)?.remainder || ""),
  );
  title.textContent = `Arguments for ${promptName}`;
  chips.innerHTML = "";
  for (const a of args) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "chat-arg-chip" + (used.has((a.name || "").toLowerCase()) ? " used" : "");
    const req = a.required ? '<span class="required-asterisk">*</span> ' : "";
    btn.innerHTML = `${req}<span class="chip-name">${escapeHtml(a.name)}</span>`;
    btn.title = a.description || a.name;
    btn.onclick = () => insertChatWorkflowArg(promptName, a);
    chips.appendChild(btn);
  }
  panel.classList.remove("hidden");
}

function insertChatWorkflowArg(promptName, field) {
  const input = $("#chat-input");
  if (!input || !field?.name) return;
  const cursor = input.selectionStart ?? input.value.length;
  const value = input.value;
  const before = value.slice(0, cursor);
  const after = value.slice(cursor);
  const runSt = getRunCommandState(value, cursor);
  const bare = getBareDiagnosticArgsState(value, cursor);
  let prefix = before;
  if (!runSt && bare) {
    const matched = matchBareDiagnosticCommand(
      before.trimStart().replace(/^(?:please\s+)?(?:run|execute|start|trigger|do|perform)\s+(?:the\s+)?(?:diagnostic\s+)?(?:workflow\s+)?/i, "").trimStart(),
    );
    if (!matched) return;
    if (!matched.remainder && !before.endsWith(" ")) prefix = before + (before.endsWith(" ") ? "" : " ");
  } else if (runSt?.phase === "args" && !getArgsTextBeforeCursor(value, cursor, promptName) && !before.endsWith(" ")) {
    prefix = before + " ";
  }
  let defaultVal = field.default != null ? String(field.default) : "";
  if (field.widget === "namespace" && !defaultVal) defaultVal = "eda";
  const insert = `${field.name}=${defaultVal || ""}`;
  const needsSep = prefix.length && !prefix.endsWith(" ") && !prefix.endsWith(",");
  input.value = prefix + (needsSep ? " " : "") + insert + after;
  const pos = prefix.length + (needsSep ? 1 : 0) + insert.length;
  input.setSelectionRange(pos, pos);
  input.focus();
  updatePromptSuggest().catch(() => {});
  refreshChatWorkflowArgsPanel().catch(() => {});
}


async function ensureMcpPrompts() {
  if (cachedMcpPrompts.length) return cachedMcpPrompts;
  try {
    const wiz = await ensurePromptCatalog().catch(() => null);
    if (wiz) {
      const serverPrompts = (wiz.prompts || wiz.mcp_prompts || []).map(promptCatalogEntryToAutocomplete);
      const wfEntries = (wiz.diagnostic_workflows || []).map((w) => ({
        name: w.key || w.name,
        description: `${w.title || w.name} (WorkflowDefinition: ${w.name})`,
        arguments: (w.arguments || []).map((a) => ({ ...a, required: !!a.required })),
        _workflowDefinition: w.name,
        _source: "workflow-definition",
      }));
      cachedMcpPrompts = mergePromptCatalog([...serverPrompts, ...wfEntries]);
      return cachedMcpPrompts;
    }
    const wf = await api("/api/workflows");
    const live = (wf && wf.prompts) ? wf.prompts : await api("/api/prompts");
    const rows = Array.isArray(live) ? live : (live && live.prompts) ? live.prompts : [];
    cachedMcpPrompts = mergePromptCatalog(rows.map((p) => promptCatalogEntryToAutocomplete(p)));
  } catch (_) {
    try {
      const live = await api("/api/prompts");
      const rows = Array.isArray(live) ? live : (live && live.prompts) ? live.prompts : [];
      cachedMcpPrompts = mergePromptCatalog(rows.map((p) => promptCatalogEntryToAutocomplete(p)));
    } catch (_2) {
      cachedMcpPrompts = mergePromptCatalog([]);
    }
  }
  return cachedMcpPrompts;
}

function normalizeRunCommandText(text) {
  let t = text;
  for (const p of FALLBACK_MCP_PROMPTS) {
    const name = p.name;
    const re = new RegExp(`\\brun(?=${name}\\b)`, "i");
    t = t.replace(re, "run ");
  }
  return t;
}

function getPromptByName(name) {
  const n = (name || "").toLowerCase();
  return cachedMcpPrompts.find((p) => p.name === name)
    || cachedMcpPrompts.find((p) => (p.name || "").toLowerCase() === n)
    || diagnosticAutocompleteEntries().find((p) => (p.name || "").toLowerCase() === n)
    || FALLBACK_MCP_PROMPTS.find((p) => p.name === name);
}

function getUsedPromptArgs(argsText) {
  const used = new Set();
  for (const hit of (argsText || "").matchAll(/\b([a-zA-Z][\w-]*)\s*=\s*([^,\s]+)/g)) {
    used.add(hit[1].toLowerCase());
  }
  return used;
}

function getArgsTextBeforeCursor(text, cursor, promptName) {
  const before = text.slice(0, cursor);
  const re = new RegExp(`(?:^|\\s)run(?:\\s+prompt)?\\s+${promptName}\\s+(.*)$`, "i");
  const m = before.match(re);
  return (m && m[1]) ? m[1] : "";
}

function getRemainingArgCandidates(st) {
  if (!st?.prompt) return [];
  return (st.prompt.arguments || []).filter((a) => !st.used.has((a.name || "").toLowerCase()));
}

function getRunCommandState(text, cursor) {
  text = normalizeRunCommandText(text);
  const before = text.slice(0, cursor);
  const runMatch = before.match(/(?:^|\s)run(?:\s+prompt)?\s*(.*)$/i);
  if (!runMatch) return null;
  const runStart = before.length - runMatch[0].length + runMatch[0].search(/run/i);
  const rest = runMatch[1] || "";
  const leading = rest.match(/^\s*/)?.[0]?.length || 0;
  const body = rest.slice(leading);

  if (!body) {
    return { phase: "prompt", query: "", replaceStart: before.length, replaceEnd: before.length, runStart };
  }

  const promptToken = body.match(/^([a-z][a-z0-9-]*)/i);
  if (!promptToken) {
    return {
      phase: "prompt",
      query: body.toLowerCase(),
      replaceStart: before.length - body.length,
      replaceEnd: before.length,
      runStart,
    };
  }

  const promptName = promptToken[1];
  const prompt = getPromptByName(promptName);
  const afterPrompt = body.slice(promptToken[0].length);
  const promptComplete = !!prompt && (afterPrompt === "" || afterPrompt.startsWith(" ") || afterPrompt.startsWith("\t"));

  if (!promptComplete) {
    return {
      phase: "prompt",
      query: promptName.toLowerCase(),
      replaceStart: before.length - body.length,
      replaceEnd: before.length - body.length + promptToken[0].length,
      runStart,
    };
  }

  const argsBeforeCursor = getArgsTextBeforeCursor(text, cursor, promptName);
  const used = getUsedPromptArgs(argsBeforeCursor);
  const tail = argsBeforeCursor.match(/(?:^|[,\s])([^\s,]*)$/)?.[1] || "";
  let argPartial = tail.replace(/=+$/, "").toLowerCase();
  if (tail.includes("=") || used.has(argPartial)) {
    argPartial = "";
  }
  const replaceStart = before.length - tail.length;

  return {
    phase: "args",
    promptName,
    prompt,
    used,
    argPartial,
    replaceStart,
    replaceEnd: cursor,
    runStart,
  };
}

function getPromptRunContext(text, cursor) {
  const before = text.slice(0, cursor);
  const runRe = /(?:^|\s)(run(?:\s+prompt)?)(?=\s|$)/i;
  const runMatch = before.match(runRe);
  if (!runMatch) return null;
  const runToken = runMatch[1];
  const runStart = before.lastIndexOf(runToken);
  const afterRun = before.slice(runStart + runToken.length);
  if (/\s+\w[\w-]*\s*[=:]/.test(afterRun)) return null;
  const trimmed = afterRun.replace(/^\s+/, "");
  const partial = (trimmed.split(/\s/)[0] || "");
  const leading = afterRun.length - trimmed.length;
  const replaceStart = runStart + runToken.length + leading;
  const replaceEnd = replaceStart + partial.length;
  return {
    query: partial.toLowerCase(),
    replaceStart,
    replaceEnd,
    runStart,
    runToken,
  };
}

function isListPromptsQuery(text, cursor) {
  const before = text.slice(0, cursor);
  return /list(?:\s+all)?\s+prompts?\s*$/i.test(before);
}

function isListWorkflowsQuery(text, cursor) {
  const before = text.slice(0, cursor).trimEnd();
  if (/^(?:list|show)(?:\s+all)?\s+workflows?\s*$/i.test(before)) return true;
  if (/^workflows?\s*$/i.test(before)) return true;
  return false;
}

function filterPromptSuggestions(query) {
  return filterRunnablePromptSuggestions(query);
}

function promptArgHint(prompt) {
  return " ";
}

function renderArgSuggest(ctx, heading = null) {
  const list = $("#chat-prompt-suggest");
  const hint = $("#chat-hint");
  if (!list || !ctx?.candidates?.length) {
    hidePromptSuggest();
    return;
  }
  list.innerHTML = "";
  if (heading) {
    const head = document.createElement("li");
    head.className = "prompt-suggest-heading";
    head.textContent = heading;
    head.style.pointerEvents = "none";
    list.appendChild(head);
  }
  ctx.candidates.forEach((a, i) => {
    const li = document.createElement("li");
    li.role = "option";
    li.dataset.arg = a.name;
    if (i === promptSuggestIndex) li.classList.add("active");
    const req = a.required ? "required" : "optional";
    li.innerHTML = `<span class="prompt-name">${escapeHtml(a.name)}=</span>`
      + `<div class="prompt-args">${req}</div>`;
    li.onmousedown = (e) => e.preventDefault();
    li.onclick = () => applyArgSuggestion(a.name, "=");
    list.appendChild(li);
  });
  list.classList.remove("hidden");
  if (hint) {
    if (!hint.dataset.defaultHint) hint.dataset.defaultHint = hint.textContent;
    hint.textContent = "↑↓ select argument · Tab or Enter to insert · Esc dismiss";
  }
}

function hidePromptSuggest() {
  const list = $("#chat-prompt-suggest");
  if (list) {
    list.classList.add("hidden");
    list.innerHTML = "";
  }
  promptSuggestIndex = -1;
  const hint = $("#chat-hint");
  if (hint && !hint.dataset.defaultHint) hint.dataset.defaultHint = hint.textContent;
  if (hint?.dataset.defaultHint) hint.textContent = hint.dataset.defaultHint;
}

function renderPromptSuggest(matches, heading = null) {
  const list = $("#chat-prompt-suggest");
  const hint = $("#chat-hint");
  if (!list) return;
  if (!matches.length) {
    hidePromptSuggest();
    return;
  }
  list.innerHTML = "";
  if (heading) {
    const head = document.createElement("li");
    head.className = "prompt-suggest-heading";
    head.textContent = heading;
    head.style.pointerEvents = "none";
    list.appendChild(head);
  }
  matches.forEach((p, i) => {
    const li = document.createElement("li");
    li.role = "option";
    li.dataset.name = p.name;
    if (i === promptSuggestIndex) li.classList.add("active");
    const req = (p.arguments || []).filter((a) => a.required).map((a) => a.name);
    const opt = (p.arguments || []).filter((a) => !a.required).map((a) => a.name);
    const argLine = [
      req.length ? `required: ${req.join(", ")}` : "",
      opt.length ? `optional: ${opt.join(", ")}` : "",
    ].filter(Boolean).join(" · ");
    li.innerHTML = `<span class="prompt-name">${escapeHtml(p.name)}</span>`
      + (p.description ? `<div class="prompt-desc">${escapeHtml(p.description)}</div>` : "")
      + (argLine ? `<div class="prompt-args">${escapeHtml(argLine)}</div>` : "");
    li.onmousedown = (e) => e.preventDefault();
    li.onclick = () => applyPromptSuggestion(p.name);
    list.appendChild(li);
  });
  list.classList.remove("hidden");
  if (hint) {
    if (!hint.dataset.defaultHint) hint.dataset.defaultHint = hint.textContent;
    hint.textContent = "↑↓ select prompt · Tab or Enter to insert · Esc dismiss";
  }
}

function applyPromptSuggestion(promptName) {
  const input = $("#chat-input");
  if (!input) return;
  const cursor = input.selectionStart ?? input.value.length;
  const value = input.value;
  const before = value.slice(0, cursor);

  // Replace on the ACTUAL input value so positions never drift from normalization.
  const runRe = /\brun(?:\s+prompt)?\s*([a-z][a-z0-9-]*)?$/i;
  const m = before.match(runRe);
  if (!m) return;

  const replaceStart = before.length - m[0].length;
  const insert = `run ${promptName} `;
  input.value = value.slice(0, replaceStart) + insert + value.slice(cursor);
  const pos = replaceStart + insert.length;
  input.setSelectionRange(pos, pos);
  input.focus();
  setTimeout(() => {
    updatePromptSuggest().catch(() => {});
    refreshChatWorkflowArgsPanel().catch(() => {});
  }, 0);
}

function applyArgSuggestion(argName, insertSuffix = "=") {
  const input = $("#chat-input");
  if (!input) return;
  const cursor = input.selectionStart ?? input.value.length;
  let ctx = getPromptArgContext(input.value, cursor);
  if (!ctx) {
    const st = getRunCommandState(input.value, cursor);
    if (!st || st.phase !== "args") return;
    ctx = { replaceStart: cursor, replaceEnd: cursor };
  }
  const insert = argName + insertSuffix;
  const before = input.value.slice(0, ctx.replaceStart);
  const after = input.value.slice(ctx.replaceEnd);
  const needsSpace = before.length && !before.endsWith(" ");
  input.value = before + (needsSpace ? " " : "") + insert + after;
  const pos = (before + (needsSpace ? " " : "") + insert).length;
  input.setSelectionRange(pos, pos);
  input.focus();
  setTimeout(() => updatePromptSuggest().catch(() => {}), 0);
}

function movePromptSuggest(delta) {
  const list = $("#chat-prompt-suggest");
  if (!list || list.classList.contains("hidden")) return false;
  const items = [...list.querySelectorAll("li[data-name], li[data-arg]")];
  if (!items.length) return false;
  promptSuggestIndex = (promptSuggestIndex + delta + items.length) % items.length;
  items.forEach((li, i) => li.classList.toggle("active", i === promptSuggestIndex));
  items[promptSuggestIndex]?.scrollIntoView({ block: "nearest" });
  return true;
}

function acceptPromptSuggest() {
  const list = $("#chat-prompt-suggest");
  if (!list || list.classList.contains("hidden")) return false;
  const activeArg = list.querySelector("li.active[data-arg]") || list.querySelector("li[data-arg]");
  if (activeArg?.dataset.arg) {
    applyArgSuggestion(activeArg.dataset.arg, "=");
    return true;
  }
  const active = list.querySelector("li.active[data-name]") || list.querySelector("li[data-name]");
  if (!active?.dataset.name) return false;
  const input = $("#chat-input");
  const cursor = input?.selectionStart ?? input?.value.length ?? 0;
  if (input && getDiagnosticPhraseState(input.value, cursor)) {
    applyDiagnosticPhraseSuggestion(active.dataset.name);
    return true;
  }
  applyPromptSuggestion(active.dataset.name);
  return true;
}


const DIAGNOSTIC_WORKFLOW_KEYS = [
  "edgeping", "systemping", "routelookup", "attachmentlookup",
  "checkdefaultbgppeers", "ping", "checkinterfaces", "islping",
];

const DIAGNOSTIC_CHAT_ALIASES = [
  ["isl ping", "islping"], ["isl-ping", "islping"],
  ["edge ping", "edgeping"], ["edge-ping", "edgeping"],
  ["system ping", "systemping"], ["system-ping", "systemping"],
  ["route lookup", "routelookup"], ["route-lookup", "routelookup"],
  ["attachment lookup", "attachmentlookup"], ["attachment-lookup", "attachmentlookup"],
  ["check default bgp peers", "checkdefaultbgppeers"], ["check bgp", "checkdefaultbgppeers"],
  ["check interfaces", "checkinterfaces"], ["check interface", "checkinterfaces"],
  ["ping", "ping"],
];

function isDiagnosticPromptCatalogEntry(p) {
  return p._runMode === "start_workflow" || p.run_mode === "start_workflow"
    || p._source === "workflow-definition" || p._workflowDefinition || p.workflow_definition;
}

function diagnosticAutocompleteEntries() {
  const names = new Set();
  const out = [];
  const add = (entry) => {
    const n = (entry.name || "").toLowerCase();
    if (!n || names.has(n)) return;
    names.add(n);
    out.push(entry);
  };
  for (const p of cachedMcpPrompts) {
    if (isDiagnosticPromptCatalogEntry(p)) add(p);
  }
  for (const key of DIAGNOSTIC_WORKFLOW_KEYS) {
    if (names.has(key)) continue;
    const cached = cachedMcpPrompts.find((p) => (p.name || "").toLowerCase() === key);
    add(cached || { name: key, description: key, arguments: [], _runMode: "start_workflow" });
  }
  for (const [phrase, key] of DIAGNOSTIC_CHAT_ALIASES) {
    if (names.has(key)) continue;
    add({ name: key, description: phrase.replace(/-/g, " "), arguments: [], _runMode: "start_workflow" });
  }
  return out;
}

function getDiagnosticPhraseState(text, cursor) {
  const before = text.slice(0, cursor);
  if (/(?:^|\s)run(?:\s+prompt)?\s/i.test(before)) return null;
  let q = before.trimStart();
  const leading = before.length - q.length;
  q = q.replace(/^(?:please\s+)?(?:run|execute|start|trigger|do|perform)\s+(?:the\s+)?(?:diagnostic\s+)?(?:workflow\s+)?/i, "").trimStart();
  const bodyStart = leading + (before.slice(leading).length - q.length);
  if (!q) return null;
  const entries = diagnosticAutocompleteEntries();
  let best = null;
  for (const entry of entries) {
    const n = (entry.name || "").toLowerCase();
    if (q.toLowerCase().startsWith(n) || n.startsWith(q.toLowerCase())) {
      if (!best || n.length > best.matchLen) best = { entry, matchLen: n.length };
    }
  }
  for (const [alias, key] of DIAGNOSTIC_CHAT_ALIASES) {
    const norm = alias.toLowerCase();
    if (q.toLowerCase().startsWith(norm) || norm.startsWith(q.toLowerCase())) {
      const entry = entries.find((e) => (e.name || "").toLowerCase() === key) || { name: key, arguments: [], _runMode: "start_workflow" };
      if (!best || norm.length > best.matchLen) best = { entry, matchLen: norm.length };
    }
  }
  if (!best) return null;
  return { query: q.toLowerCase(), replaceStart: bodyStart, replaceEnd: bodyStart + q.length, entry: best.entry };
}

function applyDiagnosticPhraseSuggestion(name) {
  const input = $("#chat-input");
  if (!input) return;
  const cursor = input.selectionStart ?? input.value.length;
  const st = getDiagnosticPhraseState(input.value, cursor);
  if (!st) return;
  const rest = input.value.slice(st.replaceEnd);
  const insert = `${name} `;
  input.value = input.value.slice(0, st.replaceStart) + insert + rest;
  const pos = st.replaceStart + insert.length;
  input.setSelectionRange(pos, pos);
  input.focus();
  setTimeout(() => updatePromptSuggest().catch(() => {}), 0);
}

async function updatePromptSuggest() {
  const input = $("#chat-input");
  if (!input) return;
  const cursor = input.selectionStart ?? input.value.length;
  await ensureMcpPrompts();
  const diagStEarly = getDiagnosticPhraseState(input.value, cursor);
  if (diagStEarly) {
    const bareExact = matchBareDiagnosticCommand(diagStEarly.query);
    if (bareExact && (bareExact.remainder || diagStEarly.query.trim() === bareExact.promptName)) {
      const bareArgs = getBareDiagnosticArgsState(input.value, cursor);
      if (bareArgs?.phase === "args") {
        await ensurePromptArguments(bareArgs.prompt);
        let candidates = getRemainingArgCandidates(bareArgs);
        if (bareArgs.argPartial) {
          candidates = candidates.filter((a) => (a.name || "").toLowerCase().startsWith(bareArgs.argPartial));
        }
        if (candidates.length) {
          promptSuggestIndex = 0;
          renderArgSuggest({
            mode: "arg",
            promptName: bareArgs.promptName,
            candidates,
            replaceStart: bareArgs.replaceStart,
            replaceEnd: bareArgs.replaceEnd,
          }, `Arguments for ${bareArgs.promptName} (remaining)`);
          refreshChatWorkflowArgsPanel().catch(() => {});
          return;
        }
      }
    }
    const entries = diagnosticAutocompleteEntries().filter((p) => {
      const n = (p.name || "").toLowerCase();
      const q = diagStEarly.query || "";
      return !q || n.includes(q) || n.startsWith(q) || q.startsWith(n);
    });
    promptSuggestIndex = entries.length ? 0 : -1;
    renderPromptSuggest(entries, "Diagnostic workflow — prefetch on send");
    refreshChatWorkflowArgsPanel().catch(() => {});
    return;
  }
  if (!cachedMcpPrompts.length) {
    hidePromptSuggest();
    return;
  }
  if (isListWorkflowsQuery(input.value, cursor)) {
    promptSuggestIndex = cachedMcpPrompts.length ? 0 : -1;
    renderPromptSuggest(cachedMcpPrompts, "Runnable workflows (MCP prompts)");
    return;
  }
  if (isListPromptsQuery(input.value, cursor)) {
    promptSuggestIndex = cachedMcpPrompts.length ? 0 : -1;
    renderPromptSuggest(cachedMcpPrompts, "Available MCP prompts");
    return;
  }
  const trimmed = input.value.trim().toLowerCase();
  if (trimmed === "run" || trimmed === "workflows" || trimmed === "workflow help") {
    promptSuggestIndex = cachedMcpPrompts.length ? 0 : -1;
    renderPromptSuggest(cachedMcpPrompts, "Type: run <name> key=value — or list workflows");
    return;
  }
  const st = getRunCommandState(input.value, cursor);
  if (!st) {
    hidePromptSuggest();
    return;
  }
  if (st.phase === "prompt") {
    const matches = filterPromptSuggestions(st.query);
    promptSuggestIndex = matches.length ? 0 : -1;
    renderPromptSuggest(matches);
    return;
  }
  const bareArgs = getBareDiagnosticArgsState(input.value, cursor);
  if (bareArgs?.phase === "args") {
    await ensurePromptArguments(bareArgs.prompt);
    let candidates = getRemainingArgCandidates(bareArgs);
    if (bareArgs.argPartial) {
      candidates = candidates.filter((a) => (a.name || "").toLowerCase().startsWith(bareArgs.argPartial));
    }
    if (candidates.length) {
      promptSuggestIndex = 0;
      renderArgSuggest({
        mode: "arg",
        promptName: bareArgs.promptName,
        candidates,
        replaceStart: bareArgs.replaceStart,
        replaceEnd: bareArgs.replaceEnd,
      }, `Arguments for ${bareArgs.promptName} (remaining)`);
      refreshChatWorkflowArgsPanel().catch(() => {});
      return;
    }
  }
  if (st.phase === "args" && st.prompt) {
    await ensurePromptArguments(st.prompt);
    let candidates = getRemainingArgCandidates(st);
    if (st.argPartial) {
      candidates = candidates.filter((a) => (a.name || "").toLowerCase().startsWith(st.argPartial));
    }
    if (candidates.length) {
      promptSuggestIndex = 0;
      renderArgSuggest({
        mode: "arg",
        promptName: st.promptName,
        candidates,
        replaceStart: st.replaceStart,
        replaceEnd: st.replaceEnd,
      }, `Arguments for ${st.promptName} (remaining)`);
      refreshChatWorkflowArgsPanel().catch(() => {});
      return;
    }
  }
  refreshChatWorkflowArgsPanel().catch(() => {});
  hidePromptSuggest();
}

function initChatPromptAutocomplete() {
  const input = $("#chat-input");
  if (!input || input.dataset.promptAc) return;
  input.dataset.promptAc = "1";
  const refresh = () => {
    updatePromptSuggest().catch(() => {});
    refreshChatWorkflowArgsPanel().catch(() => {});
  };
  input.addEventListener("input", refresh);
  input.addEventListener("keyup", refresh);
  input.addEventListener("click", refresh);
  input.addEventListener("blur", () => {
    setTimeout(() => {
      hidePromptSuggest();
      $("#chat-workflow-args")?.classList.add("hidden");
    }, 400);
  });
  input.addEventListener("focus", refresh);
  ensureMcpPrompts().catch(() => {});
}



async function loadChatStatus() {
  const el = $("#chat-status");
  const send = $("#chat-send");
  if (!el) return;
  try {
    const s = await api("/api/chat/status", { suppressAuthPrompt: true });
    if (!s.configured) {
      el.textContent = "Start Ollama (ollama serve) or set CHAT_PROVIDER=openai + CHAT_API_KEY in .env";
      if (send) send.disabled = true;
      return;
    }
    const backend = s.backend || "ollama";
    if (s.ollama_reachable === false) {
      const prefetch = s.agent_mode !== "full";
      el.textContent = prefetch
        ? `Ollama offline — prefetch (show/list/run workflows) still works · ${s.model}`
        : `Ollama not running — install from ollama.com, then: ollama pull ${s.model}`;
      if (send) send.disabled = !prefetch;
      return;
    }
    const mode = s.agent_mode === "full" ? "full agent" : "prefetch";
    el.textContent = `${backend} · ${s.model} · ${mode} · ${s.web_enabled ? "MCP + web" : "MCP only"}`;
    if (send) send.disabled = false;
  } catch (e) {
    el.textContent = e.message;
    if (send) send.disabled = true;
  }
}

function appendChatBubble(role, content, extraClass = "") {
  const box = $("#chat-messages");
  if (!box) return null;
  const div = document.createElement("div");
  div.className = `chat-bubble ${role} ${extraClass}`.trim();
  div.textContent = content;
  box.appendChild(div);
  box.scrollTop = box.scrollHeight;
  return div;
}

function appendAgentSteps(steps) {
  const box = $("#chat-messages");
  if (!box || !steps?.length) return;
  for (const s of steps) {
    const div = document.createElement("div");
    div.className = `chat-bubble reasoning phase-${s.phase || "plan"}`;
    const label = { plan: "Plan", evaluate: "Evaluate", answer: "Answer" }[s.phase] || s.phase;
    const tools = (s.tools_planned || []).filter(Boolean);
    const lines = [`[${label}]`, s.reasoning || ""];
    if (tools.length) lines.push(`Tools: ${tools.join(", ")}`);
    div.textContent = lines.filter(Boolean).join("\n");
    box.appendChild(div);
  }
  box.scrollTop = box.scrollHeight;
}

function appendReasoningTrace(trace) {
  const box = $("#chat-messages");
  if (!box) return;
  for (const step of trace || []) {
    const div = document.createElement("div");
    div.className = "chat-bubble reasoning";
    const tools = (step.tools || []).filter(Boolean);
    const parts = [];
    if (step.content) parts.push(step.content);
    if (tools.length) parts.push(`→ Tools: ${tools.join(", ")}`);
    div.textContent = parts.join("\n") || `Round ${step.round}: (model chose tools without explanation)`;
    box.appendChild(div);
  }
  box.scrollTop = box.scrollHeight;
}



function inlineMarkdown(text) {
  let s = escapeHtml(text);
  s = s.replace(/`([^`]+)`/g, "<code>$1</code>");
  s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  s = s.replace(/\[([^\]]+)\]\(([^)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
  return s;
}

function renderDocsMarkdown(md) {
  const container = document.createElement("div");
  container.className = "chat-prose-md";
  const lines = (md || "").split("\n");
  let i = 0;
  while (i < lines.length) {
    const trimmed = lines[i].trim();
    if (!trimmed) {
      i += 1;
      continue;
    }
    const heading = trimmed.match(/^(#{1,4})\s+(.*)$/);
    if (heading) {
      const level = heading[1].length;
      const h = document.createElement(`h${level}`);
      h.innerHTML = inlineMarkdown(heading[2]);
      container.appendChild(h);
      i += 1;
      continue;
    }
    if (trimmed.includes("|") && i + 1 < lines.length && /^\|?\s*[-:]+/.test(lines[i + 1].trim())) {
      const tableLines = [];
      while (i < lines.length && lines[i].trim().includes("|")) {
        tableLines.push(lines[i]);
        i += 1;
      }
      const t = renderMarkdownTable(tableLines.join("\n"));
      if (t) {
        const scroll = document.createElement("div");
        scroll.className = "chat-table-wrap scroll-region";
        scroll.appendChild(t);
        container.appendChild(scroll);
      }
      continue;
    }
    if (/^[-*]\s+/.test(trimmed)) {
      const ul = document.createElement("ul");
      while (i < lines.length) {
        const lineTrim = lines[i].trim();
        if (/^[-*]\s+/.test(lineTrim)) {
          const li = document.createElement("li");
          li.innerHTML = inlineMarkdown(lineTrim.replace(/^[-*]\s+/, ""));
          ul.appendChild(li);
          i += 1;
          continue;
        }
        if (/^\s{2,}[-*]\s+/.test(lines[i])) {
          const sub = document.createElement("ul");
          while (i < lines.length && /^\s{2,}[-*]\s+/.test(lines[i])) {
            const sli = document.createElement("li");
            sli.innerHTML = inlineMarkdown(lines[i].trim().replace(/^[-*]\s+/, ""));
            sub.appendChild(sli);
            i += 1;
          }
          if (ul.lastChild) ul.lastChild.appendChild(sub);
          continue;
        }
        break;
      }
      container.appendChild(ul);
      continue;
    }
    if (/^_[^_].*_$/.test(trimmed)) {
      const p = document.createElement("p");
      p.className = "chat-prose-muted";
      p.innerHTML = inlineMarkdown(trimmed.replace(/^_|_$/g, ""));
      container.appendChild(p);
      i += 1;
      continue;
    }
    const p = document.createElement("p");
    p.innerHTML = inlineMarkdown(trimmed);
    container.appendChild(p);
    i += 1;
  }
  return container;
}

function renderMarkdownTable(md) {
  const lines = (md || "").trim().split("\n").filter((l) => l.includes("|"));
  if (lines.length < 2) return null;
  const parse = (line) => line.split("|").map((c) => c.trim()).filter((c, i, a) => !(i === 0 && c === "") && !(i === a.length - 1 && c === ""));
  const headers = parse(lines[0]);
  const rows = lines.slice(2).map(parse).filter((r) => r.length);
  if (!headers.length || !rows.length) return null;
  const table = document.createElement("table");
  table.className = "chat-table";
  const thead = document.createElement("thead");
  const hr = document.createElement("tr");
  headers.forEach((h) => { const th = document.createElement("th"); th.textContent = h; hr.appendChild(th); });
  thead.appendChild(hr);
  table.appendChild(thead);
  const tbody = document.createElement("tbody");
  rows.forEach((row) => {
    const tr = document.createElement("tr");
    row.forEach((cell) => { const td = document.createElement("td"); td.textContent = cell; tr.appendChild(td); });
    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
  return table;
}


function serviceKindClass(kind) {
  const k = (kind || "").toLowerCase();
  if (k.includes("bridge") && k.includes("domain")) return "bd";
  if (k.includes("router") && !k.includes("interface")) return "router";
  if (k === "vlan") return "vlan";
  if (k === "irb") return "irb";
  if (k.includes("routed")) return "routed";
  if (k.includes("bridgeinterface") || k === "bridgeinterface") return "bridge-if";
  return "other";
}


function fabricKindClass(kind) {
  const k = (kind || "").toLowerCase();
  if (k.includes("defaultinterface") || k === "interface") return "fabric-if";
  if (k.includes("bgppeer") || k.includes("bgpgroup")) return "fabric-bgp";
  if (k === "isl") return "fabric-isl";
  return "fabric-other";
}

function sectionKindClass(title) {
  const t = (title || "").toLowerCase();
  if (t === "status" || t.startsWith("status")) return "section-status";
  if (t.includes("config")) return "section-config";
  return "section-extra";
}

function toneForStatus(status) {
  const s = (status || "").toLowerCase();
  if (/\b(up|healthy|established|active|running|enable|ready)\b/.test(s)) return "ok";
  if (/\b(down|fail|error|idle|disable|notready)\b/.test(s)) return "bad";
  if (/\b(degraded|warn|pending|partial|unknown)\b/.test(s)) return "warn";
  return "neutral";
}

function serviceComponentIpPrefix(c) {
  if (c?.ip_prefix && c.ip_prefix !== "—") return c.ip_prefix;
  const detail = String(c?.detail || "");
  const m = detail.match(/ip=([^,]+)/);
  return m ? m[1].trim() : null;
}

function shouldShowVlanId(c) {
  const t = String(c?.iface_type || c?.type || "").toLowerCase();
  if (t === "loopback" || t === "system") return false;
  return Boolean(c?.vlan_id && c.vlan_id !== "—");
}



function crListSupportsCompare(display) {
  if (!display || display.type !== "cr_list_cards") return false;
  if (display.compare_mode) return true;
  const cards = display.cards || [];
  if (!cards.length) return false;
  return cards.every((c) => {
    const rt = String(c.resource_type || "").toLowerCase();
    const kind = String(c.kind || "").toLowerCase().replace(/\s+/g, "");
    return rt === "toponode" || kind === "toponode";
  });
}

function crListItemKey(item) {
  return item.compare_key || `TopoNode:${item.namespace || "?"}/${item.name || "?"}`;
}

function nodeCompareCounts(item) {
  const summary = item.compare_summary || {};
  const fields = summary.fields || {};
  return {
    name: item.name || "—",
    namespace: fields.namespace || item.namespace || "—",
    sync_state: fields.sync_state || item.sync_state || "—",
    oper_state: fields.oper_state || item.oper_state || "—",
    platform: fields.platform || item.platform || "—",
    role: fields.role || item.role || "—",
    node_state: fields.node_state || item.node_state || "—",
    address: fields.address || item.address || "—",
    health: (item.health || {}).label || "—",
    oper: operSummaryText(summary.oper || {}),
  };
}

const NODE_DIFF_FIELDS = [
  { key: "namespace", label: "Namespace" },
  { key: "sync_state", label: "Sync state" },
  { key: "oper_state", label: "Oper state" },
  { key: "platform", label: "Platform" },
  { key: "role", label: "Role" },
  { key: "node_state", label: "Node state" },
  { key: "address", label: "Address" },
  { key: "health", label: "Health" },
  { key: "oper", label: "Oper summary" },
];

function renderCrListComparePanel(items, selectedKeys) {
  const panel = document.createElement("div");
  panel.className = "card-compare-panel cr-list-compare-panel hidden";
  const headers = ["Node", "Namespace", "Sync", "Oper", "Platform", "Role", "Node state", "Address", "Health"];
  const rows = items.filter((item) => selectedKeys.has(crListItemKey(item))).map((item) => {
    const c = nodeCompareCounts(item);
    const badge = renderHealthBadge(item.health);
    return [c.name, c.namespace, c.sync_state, c.oper_state, c.platform, c.role, c.node_state, c.address, badge || c.health];
  });
  panel.appendChild(renderCompareTable(headers, rows));
  return panel;
}

function renderCrListDiffPanel(items, selectedKeys) {
  const selected = items.filter((item) => selectedKeys.has(crListItemKey(item)));
  const wrap = document.createElement("div");
  wrap.className = "card-diff-panel-wrap hidden";
  wrap.appendChild(renderDiffPanel(NODE_DIFF_FIELDS, selected, nodeCompareCounts));
  return wrap;
}

function refreshCrListComparePanel(root) {
  const state = getCardCompareState(root);
  const items = root._crListData || [];
  const oldCompare = root.querySelector(".cr-list-compare-panel");
  if (!oldCompare) return;
  const panel = renderCrListComparePanel(items, state.compare);
  panel.classList.toggle("hidden", !state.compareView || state.compare.size < 2);
  oldCompare.replaceWith(panel);
  const diffPanel = renderCrListDiffPanel(items, state.compare);
  diffPanel.classList.toggle("hidden", !state.compareView || !state.diffView || state.compare.size < 2);
  mountDiffPanel(root, diffPanel, ".cr-list-compare-panel");
}

function applyCrListCardLayout(root) {
  applyCardCompareLayout(root, {
    classPrefix: "cr-list",
    rootClass: "cr-list-cards",
    cardSelector: ".cr-list-card",
    itemKeyAttr: "data-cr-list-key",
    refreshComparePanel: refreshCrListComparePanel,
  });
}


function isTopoNodeCrListItem(item) {
  const rt = String(item?.resource_type || "").toLowerCase();
  const kind = String(item?.kind || "").toLowerCase().replace(/\s+/g, "");
  return rt === "toponode" || kind === "toponode";
}

function crListSyncAccent(item) {
  if (item?.sync_accent) return item.sync_accent;
  if (item?.node_state_box?.tone) return item.node_state_box.tone;
  const syncChip = (item?.chips || []).find((c) => String(c?.label || "").toLowerCase() === "sync");
  if (syncChip?.tone) return syncChip.tone;
  const level = item?.health?.level;
  if (level === "healthy") return "ok";
  if (level === "unhealthy") return "bad";
  if (level === "degraded") return "warn";
  return "neutral";
}

function crListShouldShowHealthBadge(item) {
  if (isTopoNodeCrListItem(item)) return false;
  return !crListHasOperStateChip(item);
}

function renderNodeStateBox(box) {
  if (!box) return null;
  const el = document.createElement("div");
  el.className = `node-state-box tone-${box.tone || "neutral"}`;
  const label = document.createElement("span");
  label.className = "node-state-box-label";
  label.textContent = box.label || "Node state";
  const value = document.createElement("span");
  value.className = "node-state-box-value";
  value.textContent = box.value || "—";
  el.appendChild(label);
  el.appendChild(value);
  return el;
}

function crListHasOperStateChip(item) {
  return (item?.chips || []).some((c) => {
    const label = String(c?.label || "").toLowerCase();
    return label.startsWith("oper") || label.includes("oper state");
  });
}

function renderHealthBadge(health) {
  if (!health) return null;
  const span = document.createElement("span");
  const level = health.level || "unknown";
  span.className = `health-badge health-${level}`;
  span.textContent = health.label || level;
  return span;
}

function renderStatusChips(chips, { excludeSync = false } = {}) {
  if (!chips?.length) return null;
  const row = document.createElement("div");
  row.className = "status-chip-row";
  chips.forEach((c) => {
    if (excludeSync && String(c?.label || "").toLowerCase() === "sync") return;
    const chip = document.createElement("span");
    const classes = [`status-chip`, `tone-${c.tone || "neutral"}`];
    if (c.prominent) classes.push("sync-chip", "prominent");
    chip.className = classes.join(" ");
    chip.textContent = `${c.label}: ${c.value}`;
    row.appendChild(chip);
  });
  if (!row.childElementCount) return null;
  return row;
}


function createCollapsibleSection(title, count, bodyEl, { open = false, kindClass = "" } = {}) {
  const section = document.createElement("details");
  section.className = "collapsible-section" + (kindClass ? ` kind-${kindClass}` : "");
  if (open) section.open = true;
  const summary = document.createElement("summary");
  summary.className = "collapsible-summary";
  const label = document.createElement("span");
  label.className = "collapsible-title";
  label.textContent = title;
  const badge = document.createElement("span");
  badge.className = "collapsible-count";
  badge.textContent = String(count);
  summary.appendChild(label);
  summary.appendChild(badge);
  section.appendChild(summary);
  const body = document.createElement("div");
  body.className = "collapsible-body";
  body.appendChild(bodyEl);
  section.appendChild(body);
  return section;
}


const KIND_RESOURCE_TYPE = {
  DefaultInterface: "defaultinterface",
  DefaultBGPPeer: "defaultbgppeer",
  DefaultLDPInterface: "defaultldpinterface",
  DefaultBGPGroup: "defaultbgpgroup",
  ISL: "isl",
  Interface: "interface",
  BridgeDomain: "bridgedomain",
  Router: "router",
  VLAN: "vlan",
  IRB: "irbinterface",
  RoutedInterface: "routedinterface",
  BridgeInterface: "bridgeinterface",
  VirtualNetwork: "virtualnetwork",
  Fabric: "fabric",
  TopoLink: "topolink",
  RouterInterconnect: "routerinterconnect",
  BridgeDomainInterconnect: "bridgedomaininterconnect",
};

function resourceTypeForItem(item, fallbackKind) {
  if (item?.resource_type) return item.resource_type;
  const kind = item?.kind || fallbackKind || "";
  return KIND_RESOURCE_TYPE[kind] || kind.toLowerCase().replace(/\s+/g, "");
}

function makeDrillableChip(labelText, item, fallbackKind) {
  const chip = document.createElement("button");
  chip.type = "button";
  const tone = item?.status_tone || toneForStatus(item?.status);
  chip.className = `service-chip drillable tone-${tone}`;
  chip.textContent = labelText;
  if (item?.detail && item.detail !== "—") chip.title = `Click for detail — ${item.detail}`;
  else chip.title = "Click for full detail";
  const resourceType = resourceTypeForItem(item, fallbackKind);
  const name = item?.name || item?.component;
  if (resourceType && name && name !== "—") {
    chip.addEventListener("click", (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      drillDownResource(resourceType, name, chip);
    });
  } else {
    chip.disabled = true;
    chip.classList.remove("drillable");
  }
  return chip;
}

/** Shared header actions for fabric / service / interconnect cards. */
function createCardActions({ resourceType, name, onShowDetails }) {
  const actions = document.createElement("div");
  actions.className = "card-header-actions";
  if (!name || name === "—" || !resourceType) return actions;

  const detailBtn = document.createElement("button");
  detailBtn.type = "button";
  detailBtn.className = "card-action-btn";
  detailBtn.title = "Show details";
  detailBtn.textContent = "Show Details";
  detailBtn.addEventListener("click", (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
    if (typeof onShowDetails === "function") onShowDetails(detailBtn, ev);
    else drillDownResource(resourceType, name, detailBtn);
  });
  actions.appendChild(detailBtn);

  const crBtn = document.createElement("button");
  crBtn.type = "button";
  crBtn.className = "card-action-btn";
  crBtn.title = "View CR YAML/JSON";
  crBtn.textContent = "View CR";
  crBtn.addEventListener("click", (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
    viewCrRaw(resourceType, name, crBtn);
  });
  actions.appendChild(crBtn);
  return actions;
}

function extractCrFromToolResult(result) {
  if (!result || typeof result !== "object") return null;
  const sc = result.structuredContent || result;
  if (sc && typeof sc === "object") {
    if (Array.isArray(sc.data) && sc.data.length === 1 && sc.data[0]) return sc.data[0];
    if (sc.kind && (sc.spec != null || sc.metadata)) return sc;
  }
  for (const block of result.content || []) {
    if (!block || block.type !== "text") continue;
    try {
      const parsed = JSON.parse(block.text || "");
      if (parsed?.kind) return parsed;
      if (Array.isArray(parsed?.data) && parsed.data[0]) return parsed.data[0];
    } catch {
      /* ignore non-JSON text blocks */
    }
  }
  return null;
}

async function viewCrRaw(resourceType, name, anchorEl) {
  if (!resourceType || !name) return;
  const card = anchorEl?.closest(".service-card");
  let panel = card?.querySelector(`.cr-raw-panel[data-resource="${CSS.escape(name)}"]`);
  if (panel?.dataset.loaded === "true") {
    panel.classList.toggle("hidden");
    anchorEl?.classList.toggle("active", !panel.classList.contains("hidden"));
    return;
  }
  if (!panel && card) {
    panel = document.createElement("div");
    panel.className = "cr-raw-panel";
    panel.dataset.resource = name;
    card.appendChild(panel);
  }
  if (!panel) return;
  panel.classList.remove("hidden");
  panel.innerHTML = '<div class="inline-detail-loading">Loading CR…</div>';
  anchorEl?.classList.add("loading");
  try {
    const result = await api("/api/tools/call", {
      method: "POST",
      body: JSON.stringify({ name: "get_eda_cr", arguments: { resource_type: resourceType, name } }),
    });
    if (result?.isError) throw new Error(toolResultErrorText(result));
    const cr = extractCrFromToolResult(result) || result;
    panel.innerHTML = "";
    panel.dataset.loaded = "true";
    const title = document.createElement("div");
    title.className = "inline-detail-title";
    title.textContent = `CR — ${resourceType} / ${name}`;
    panel.appendChild(title);
    const pre = document.createElement("pre");
    pre.className = "cr-raw-json";
    pre.textContent = JSON.stringify(cr, null, 2);
    panel.appendChild(pre);
    anchorEl?.classList.add("active");
  } catch (err) {
    panel.innerHTML = `<div class="inline-detail-error">${escapeHtml(err.message || String(err))}</div>`;
  } finally {
    anchorEl?.classList.remove("loading");
  }
}

async function drillDownResource(resourceType, name, anchorEl) {
  if (!resourceType || !name) return;
  const fabricCard = anchorEl?.closest(".fabric-card");
  const fabricRoot = anchorEl?.closest(".fabric-cards");
  if (fabricCard && fabricRoot) {
    const fabricName = fabricCard.dataset.fabricName;
    if (fabricName) setFabricFocus(fabricRoot, fabricName);
    return drillDownInFabricDrawer(resourceType, name, anchorEl);
  }
  const card = anchorEl?.closest(".service-card");
  const host = anchorEl?.closest(".service-chip-list, .cr-list-cards, .service-card-body, .standalone-list, .interconnect-card, .service-card")
    || anchorEl?.parentElement;
  let panel = host?.querySelector(`.inline-detail-panel[data-resource="${CSS.escape(name)}"]`);
  if (panel?.dataset.loaded === "true") {
    panel.classList.toggle("hidden");
    anchorEl?.classList.toggle("active", !panel.classList.contains("hidden"));
    return;
  }
  if (!panel && anchorEl) {
    panel = document.createElement("div");
    panel.className = "inline-detail-panel";
    panel.dataset.resource = name;
    if (card && anchorEl.closest(".card-header-actions")) card.appendChild(panel);
    else anchorEl.insertAdjacentElement("afterend", panel);
  }
  if (!panel) return;
  panel.classList.remove("hidden");
  panel.innerHTML = '<div class="inline-detail-loading">Loading detail…</div>';
  anchorEl?.classList.add("loading");
  try {
    const result = await api("/api/tools/call", {
      method: "POST",
      body: JSON.stringify({ name: "get_eda_cr", arguments: { resource_type: resourceType, name } }),
    });
    if (result?.isError) throw new Error(toolResultErrorText(result));
    const display = await api("/api/tools/format", {
      method: "POST",
      body: JSON.stringify({ name: "get_eda_cr", result }),
    });
    panel.innerHTML = "";
    panel.dataset.loaded = "true";
    const title = document.createElement("div");
    title.className = "inline-detail-title";
    title.textContent = display?.title || `${resourceType} — ${name}`;
    panel.appendChild(title);
    const cards = renderResourceDetailCards(display);
    if (cards) panel.appendChild(cards);
    else if (display?.markdown) {
      const prose = document.createElement("div");
      prose.className = "chat-prose cr-report";
      prose.appendChild(renderDocsMarkdown(display.markdown));
      panel.appendChild(prose);
    } else {
      panel.textContent = display?.summary || "Detail loaded.";
    }
    anchorEl?.classList.add("active");
  } catch (err) {
    panel.innerHTML = `<div class="inline-detail-error">${escapeHtml(err.message || String(err))}</div>`;
  } finally {
    anchorEl?.classList.remove("loading");
  }
}

function ensureFabricDetailDrawer() {
  if (fabricDetailDrawer) return fabricDetailDrawer;
  const backdrop = document.createElement("div");
  backdrop.className = "fabric-detail-backdrop hidden";
  backdrop.addEventListener("click", closeFabricDetailDrawer);
  const drawer = document.createElement("aside");
  drawer.className = "fabric-detail-drawer hidden";
  drawer.setAttribute("aria-label", "Resource detail");
  const header = document.createElement("header");
  header.className = "fabric-detail-drawer-header";
  const titleEl = document.createElement("h4");
  titleEl.className = "fabric-detail-drawer-title";
  const closeBtn = document.createElement("button");
  closeBtn.type = "button";
  closeBtn.className = "fabric-detail-drawer-close";
  closeBtn.textContent = "×";
  closeBtn.title = "Close";
  closeBtn.addEventListener("click", closeFabricDetailDrawer);
  header.appendChild(titleEl);
  header.appendChild(closeBtn);
  const body = document.createElement("div");
  body.className = "fabric-detail-drawer-body scroll-region";
  drawer.appendChild(header);
  drawer.appendChild(body);
  document.body.appendChild(backdrop);
  document.body.appendChild(drawer);
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape" && !drawer.classList.contains("hidden")) closeFabricDetailDrawer();
  });
  fabricDetailDrawer = { backdrop, drawer, titleEl, body };
  return fabricDetailDrawer;
}

function openFabricDetailDrawer(title, contentNode) {
  const ui = ensureFabricDetailDrawer();
  ui.titleEl.textContent = title || "Detail";
  ui.body.innerHTML = "";
  if (contentNode) ui.body.appendChild(contentNode);
  ui.backdrop.classList.remove("hidden");
  ui.drawer.classList.remove("hidden");
  document.body.classList.add("fabric-drawer-open");
}

function closeFabricDetailDrawer() {
  if (!fabricDetailDrawer) return;
  fabricDetailDrawer.backdrop.classList.add("hidden");
  fabricDetailDrawer.drawer.classList.add("hidden");
  fabricDetailDrawer.body.innerHTML = "";
  document.body.classList.remove("fabric-drawer-open");
  document.querySelectorAll(".service-chip.drillable.active").forEach((el) => el.classList.remove("active"));
}

async function drillDownInFabricDrawer(resourceType, name, anchorEl) {
  const ui = ensureFabricDetailDrawer();
  openFabricDetailDrawer(`${resourceType} — ${name}`, null);
  ui.body.innerHTML = '<div class="inline-detail-loading">Loading detail…</div>';
  anchorEl?.classList.add("loading");
  try {
    const result = await api("/api/tools/call", {
      method: "POST",
      body: JSON.stringify({ name: "get_eda_cr", arguments: { resource_type: resourceType, name } }),
    });
    if (result?.isError) throw new Error(toolResultErrorText(result));
    const display = await api("/api/tools/format", {
      method: "POST",
      body: JSON.stringify({ name: "get_eda_cr", result }),
    });
    ui.body.innerHTML = "";
    ui.titleEl.textContent = display?.title || `${resourceType} — ${name}`;
    const wrapper = document.createElement("div");
    wrapper.className = "fabric-detail-drawer-content";
    const cards = renderResourceDetailCards(display);
    if (cards) wrapper.appendChild(cards);
    else if (display?.markdown) {
      const prose = document.createElement("div");
      prose.className = "chat-prose cr-report";
      prose.appendChild(renderDocsMarkdown(display.markdown));
      wrapper.appendChild(prose);
    } else {
      wrapper.textContent = display?.summary || "Detail loaded.";
    }
    ui.body.appendChild(wrapper);
    anchorEl?.classList.add("active");
  } catch (err) {
    ui.body.innerHTML = `<div class="inline-detail-error">${escapeHtml(err.message || String(err))}</div>`;
  } finally {
    anchorEl?.classList.remove("loading");
  }
}

function getCardCompareState(root, defaults = {}) {
  if (!cardCompareState.has(root)) {
    cardCompareState.set(root, {
      focused: null,
      compare: new Set(),
      compareView: false,
      diffView: false,
      showAll: false,
      ...defaults,
    });
  }
  return cardCompareState.get(root);
}

function getFabricRootState(root) {
  return getCardCompareState(root);
}

function getServiceRootState(root) {
  return getCardCompareState(root);
}

function operSummaryText(oper) {
  if (!oper || typeof oper !== "object") return "—";
  const parts = [];
  if (oper.ok) parts.push(`${oper.ok} up`);
  if (oper.bad) parts.push(`${oper.bad} down`);
  if (oper.warn) parts.push(`${oper.warn} warn`);
  const neutral = oper.neutral || 0;
  if (neutral && !oper.ok && !oper.bad && !oper.warn) parts.push(`${neutral} unknown`);
  return parts.length ? parts.join(", ") : "—";
}

function createCompareCheckbox(root, itemKey, { classPrefix = "card", onChange } = {}) {
  const state = getCardCompareState(root);
  const compareWrap = document.createElement("label");
  compareWrap.className = `${classPrefix}-compare-check-wrap card-compare-check-wrap`;
  compareWrap.title = "Select for compare";
  const compareChk = document.createElement("input");
  compareChk.type = "checkbox";
  compareChk.className = `${classPrefix}-compare-check card-compare-check`;
  compareChk.title = "Select for compare";
  compareChk.checked = state.compare.has(itemKey);
  compareChk.addEventListener("change", (ev) => {
    if (ev.target.checked) state.compare.add(itemKey);
    else state.compare.delete(itemKey);
    if (onChange) onChange();
    else applyCardCompareLayout(root);
  });
  compareWrap.appendChild(compareChk);
  const compareLbl = document.createElement("span");
  compareLbl.className = "card-compare-label";
  compareLbl.textContent = "Compare";
  compareWrap.appendChild(compareLbl);
  return compareWrap;
}

function renderCompareTable(headers, rowData) {
  const table = document.createElement("table");
  table.className = "chat-table card-compare-table";
  const thead = document.createElement("thead");
  const hr = document.createElement("tr");
  headers.forEach((h) => {
    const th = document.createElement("th");
    th.textContent = h;
    hr.appendChild(th);
  });
  thead.appendChild(hr);
  table.appendChild(thead);
  const tbody = document.createElement("tbody");
  rowData.forEach((cells) => {
    const tr = document.createElement("tr");
    cells.forEach((cell, idx) => {
      const td = document.createElement("td");
      if (cell && cell.nodeType === 1) td.appendChild(cell);
      else td.textContent = cell == null || cell === "" ? "—" : String(cell);
      tr.appendChild(td);
    });
    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
  return table;
}

function renderDiffEmptyState(panel, message = "No differences to show") {
  const empty = document.createElement("div");
  empty.className = "card-diff-empty";
  empty.textContent = message;
  panel.appendChild(empty);
}

function mountDiffPanel(root, diffPanel, comparePanelSelector) {
  const oldDiff = root.querySelector(".card-diff-panel-wrap");
  if (oldDiff) {
    oldDiff.replaceWith(diffPanel);
    return;
  }
  const comparePanel = root.querySelector(comparePanelSelector) || root.querySelector(".card-compare-panel");
  if (comparePanel) comparePanel.insertAdjacentElement("afterend", diffPanel);
  else root.appendChild(diffPanel);
}

function renderDiffPanel(fieldDefs, items, getValues) {
  const panel = document.createElement("div");
  panel.className = "card-diff-panel";
  const title = document.createElement("div");
  title.className = "card-diff-title";
  title.textContent = "Differences (highlighted vs first selected)";
  panel.appendChild(title);

  if (items.length < 2) {
    renderDiffEmptyState(panel);
    return panel;
  }

  const rows = fieldDefs.map((def) => {
    const values = items.map((item) => String(getValues(item)[def.key] ?? "—"));
    const baseVal = values[0];
    const allSame = values.every((v) => v === baseVal);
    return { def, values, baseVal, allSame };
  });
  if (rows.every((row) => row.allSame)) {
    renderDiffEmptyState(panel);
    return panel;
  }

  const table = document.createElement("table");
  table.className = "chat-table card-diff-table";
  const thead = document.createElement("thead");
  const hr = document.createElement("tr");
  const fieldTh = document.createElement("th");
  fieldTh.textContent = "Field";
  hr.appendChild(fieldTh);
  items.forEach((item) => {
    const th = document.createElement("th");
    th.textContent = getValues(item).name || "—";
    hr.appendChild(th);
  });
  thead.appendChild(hr);
  table.appendChild(thead);
  const tbody = document.createElement("tbody");
  rows.forEach(({ def, values, baseVal, allSame }) => {
    const tr = document.createElement("tr");
    const labelTd = document.createElement("td");
    labelTd.className = "card-diff-field";
    labelTd.textContent = def.label;
    tr.appendChild(labelTd);
    values.forEach((val) => {
      const td = document.createElement("td");
      td.textContent = val;
      if (allSame || val === baseVal) td.classList.add("diff-cell-same");
      else td.classList.add("diff-cell-diff");
      tr.appendChild(td);
    });
    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
  panel.appendChild(table);
  return panel;
}

function createCompareToolbar(root, { classPrefix, hint, hasFocus = false, onShowAll, onCompare, onBack, onRunDiff }) {
  const state = getCardCompareState(root);
  const toolbar = document.createElement("div");
  toolbar.className = `${classPrefix}-toolbar card-compare-toolbar`;
  if (hasFocus) {
    const showAllBtn = document.createElement("button");
    showAllBtn.type = "button";
    showAllBtn.className = `${classPrefix}-toolbar-btn ${classPrefix}-show-all-btn card-toolbar-btn hidden`;
    showAllBtn.textContent = "Show all";
    showAllBtn.addEventListener("click", () => onShowAll?.());
    toolbar.appendChild(showAllBtn);
  }
  const hintEl = document.createElement("span");
  hintEl.className = `${classPrefix}-toolbar-hint card-toolbar-hint`;
  hintEl.textContent = hint;
  toolbar.appendChild(hintEl);
  const compareBtn = document.createElement("button");
  compareBtn.type = "button";
  compareBtn.className = `${classPrefix}-toolbar-btn ${classPrefix}-compare-btn card-toolbar-btn`;
  compareBtn.disabled = true;
  compareBtn.textContent = "Compare selected";
  compareBtn.addEventListener("click", () => onCompare?.());
  toolbar.appendChild(compareBtn);
  const diffBtn = document.createElement("button");
  diffBtn.type = "button";
  diffBtn.className = `${classPrefix}-toolbar-btn ${classPrefix}-diff-btn card-toolbar-btn hidden`;
  diffBtn.textContent = "Run diff";
  diffBtn.addEventListener("click", () => onRunDiff?.());
  toolbar.appendChild(diffBtn);
  const backBtn = document.createElement("button");
  backBtn.type = "button";
  backBtn.className = `${classPrefix}-toolbar-btn ${classPrefix}-back-cards-btn card-toolbar-btn hidden`;
  backBtn.textContent = "Back to cards";
  backBtn.addEventListener("click", () => onBack?.());
  toolbar.appendChild(backBtn);
  return toolbar;
}

function updateCompareToolbar(root, { classPrefix, showAllLabel } = {}) {
  const state = getCardCompareState(root);
  const inCompare = state.compareView && state.compare.size >= 2;
  const toolbar = root.querySelector(`.${classPrefix}-toolbar`);
  if (!toolbar) return;
  const compareCount = state.compare.size;
  const compareBtn = toolbar.querySelector(`.${classPrefix}-compare-btn`);
  if (compareBtn) {
    compareBtn.disabled = compareCount < 2;
    compareBtn.textContent = compareCount >= 2 ? `Compare ${compareCount} selected` : "Compare selected";
  }
  toolbar.querySelector(`.${classPrefix}-show-all-btn`)?.classList.toggle("hidden", !state.focused || state.showAll);
  toolbar.querySelector(`.${classPrefix}-back-cards-btn`)?.classList.toggle("hidden", !inCompare);
  const diffBtn = toolbar.querySelector(`.${classPrefix}-diff-btn`);
  if (diffBtn) {
    diffBtn.classList.toggle("hidden", !inCompare);
    diffBtn.textContent = state.diffView ? "Hide diff" : "Run diff";
  }
}

function applyCardCompareLayout(root, {
  classPrefix,
  rootClass,
  cardSelector,
  itemKeyAttr,
  refreshComparePanel,
  applyFocusLayout,
} = {}) {
  const state = getCardCompareState(root);
  const inCompare = state.compareView && state.compare.size >= 2;
  root.classList.toggle(`${rootClass}--compare-mode`, inCompare);
  if (applyFocusLayout) applyFocusLayout(state);
  updateCompareToolbar(root, { classPrefix });
  root.querySelectorAll(cardSelector).forEach((card) => {
    const key = card.getAttribute(itemKeyAttr);
    const chk = card.querySelector(".card-compare-check");
    if (chk) chk.checked = state.compare.has(key);
  });
  const comparePanel = root.querySelector(".card-compare-panel");
  const diffPanel = root.querySelector(".card-diff-panel-wrap");
  const cardsGrid = root.querySelector(`.${classPrefix}-cards-grid`) || root.querySelector(".service-cards-grid");
  if (comparePanel) comparePanel.classList.toggle("hidden", !inCompare);
  if (diffPanel) diffPanel.classList.toggle("hidden", !inCompare || !state.diffView);
  if (cardsGrid) cardsGrid.classList.toggle("hidden", inCompare);
  if (inCompare && refreshComparePanel) refreshComparePanel(root);
}

function fabricCompareCounts(fabric) {
  const summary = fabric.compare_summary || {};
  const counts = summary.counts || {};
  const byKind = {};
  for (const c of fabric.components || []) {
    const k = c.kind || "Other";
    byKind[k] = (byKind[k] || 0) + 1;
  }
  return {
    name: fabric.name || "—",
    namespace: fabric.namespace || "—",
    health: (fabric.health || {}).label || "—",
    DefaultInterface: counts.DefaultInterface ?? byKind.DefaultInterface ?? 0,
    DefaultBGPPeer: counts.DefaultBGPPeer ?? byKind.DefaultBGPPeer ?? 0,
    ISL: counts.ISL ?? byKind.ISL ?? 0,
    Interface: counts.Interface ?? byKind.Interface ?? 0,
    oper: operSummaryText(summary.oper || {}),
  };
}

const FABRIC_DIFF_FIELDS = [
  { key: "namespace", label: "Namespace" },
  { key: "health", label: "Health" },
  { key: "DefaultInterface", label: "DefaultInterface" },
  { key: "DefaultBGPPeer", label: "BGPPeer" },
  { key: "ISL", label: "ISL" },
  { key: "Interface", label: "Interface" },
  { key: "oper", label: "Oper summary" },
];

function renderFabricComparePanel(fabrics, selectedNames) {
  const panel = document.createElement("div");
  panel.className = "card-compare-panel fabric-compare-panel hidden";
  const headers = ["Fabric", "Health", "DefaultInterface", "BGPPeer", "ISL", "Interface", "Oper summary"];
  const rows = fabrics.filter((f) => selectedNames.has(f.name)).map((fabric) => {
    const counts = fabricCompareCounts(fabric);
    const badge = renderHealthBadge(fabric.health);
    return [counts.name, badge || counts.health, counts.DefaultInterface, counts.DefaultBGPPeer, counts.ISL, counts.Interface, counts.oper];
  });
  panel.appendChild(renderCompareTable(headers, rows));
  return panel;
}

function renderFabricDiffPanel(fabrics, selectedNames) {
  const items = fabrics.filter((f) => selectedNames.has(f.name));
  const wrap = document.createElement("div");
  wrap.className = "card-diff-panel-wrap hidden";
  wrap.appendChild(renderDiffPanel(FABRIC_DIFF_FIELDS, items, fabricCompareCounts));
  return wrap;
}

function refreshFabricComparePanel(root) {
  const state = getFabricRootState(root);
  const fabrics = root._fabricData || [];
  const oldCompare = root.querySelector(".fabric-compare-panel");
  if (!oldCompare) return;
  const panel = renderFabricComparePanel(fabrics, state.compare);
  panel.classList.toggle("hidden", !state.compareView || state.compare.size < 2);
  oldCompare.replaceWith(panel);
  const diffPanel = renderFabricDiffPanel(fabrics, state.compare);
  diffPanel.classList.toggle("hidden", !state.compareView || !state.diffView || state.compare.size < 2);
  mountDiffPanel(root, diffPanel, ".fabric-compare-panel");
}

function applyFabricCardLayout(root) {
  const state = getFabricRootState(root);
  const focused = state.focused;
  const inFocus = Boolean(focused) && !state.showAll;
  root.classList.toggle("fabric-cards--focus-mode", inFocus);
  applyCardCompareLayout(root, {
    classPrefix: "fabric",
    rootClass: "fabric-cards",
    cardSelector: ".fabric-card",
    itemKeyAttr: "data-fabric-name",
    refreshComparePanel: refreshFabricComparePanel,
    applyFocusLayout: () => {
      root.querySelectorAll(".fabric-card").forEach((card) => {
        const name = card.dataset.fabricName;
        const isFocused = name === focused;
        card.classList.toggle("fabric-card--focused", inFocus && isFocused);
        card.classList.toggle("fabric-card--collapsed", inFocus && !isFocused);
      });
    },
  });
}

function setFabricFocus(root, fabricName) {
  const state = getFabricRootState(root);
  state.focused = fabricName;
  state.showAll = false;
  state.compareView = false;
  state.diffView = false;
  applyFabricCardLayout(root);
  const card = root.querySelector(`.fabric-card[data-fabric-name="${CSS.escape(fabricName)}"]`);
  if (card) card.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function clearFabricFocus(root) {
  const state = getFabricRootState(root);
  state.focused = null;
  state.showAll = true;
  applyFabricCardLayout(root);
}

function bindFabricAccordionSingleOpen(card, root) {
  const sections = card.querySelectorAll(".collapsible-section");
  sections.forEach((section) => {
    section.addEventListener("toggle", () => {
      const state = getFabricRootState(root);
      if (!state.focused || state.showAll) return;
      if (!section.open) return;
      sections.forEach((s) => { if (s !== section) s.open = false; });
    });
  });
}

function renderFabricToolbar(root) {
  const state = getFabricRootState(root);
  const toolbar = createCompareToolbar(root, {
    classPrefix: "fabric",
    hint: "Check Compare on 2+ fabrics to compare side-by-side",
    hasFocus: true,
    onShowAll: () => clearFabricFocus(root),
    onCompare: () => {
      if (state.compare.size < 2) return;
      state.compareView = true;
      state.diffView = false;
      state.focused = null;
      state.showAll = true;
      applyFabricCardLayout(root);
    },
    onBack: () => {
      state.compareView = false;
      state.diffView = false;
      applyFabricCardLayout(root);
    },
    onRunDiff: () => {
      state.diffView = !state.diffView;
      applyFabricCardLayout(root);
    },
  });
  const showAllBtn = toolbar.querySelector(".fabric-show-all-btn");
  if (showAllBtn) showAllBtn.textContent = "Show all fabrics";
  return toolbar;
}

function serviceCompareCounts(vnet) {
  const summary = vnet.compare_summary || {};
  const counts = summary.counts || {};
  const fields = summary.fields || {};
  const byKind = {};
  for (const c of vnet.components || []) {
    const k = c.kind || "Other";
    byKind[k] = (byKind[k] || 0) + 1;
  }
  const kinds = ["BridgeDomain", "Router", "VLAN", "IRB", "RoutedInterface", "BridgeInterface"];
  const out = {
    name: vnet.name || "—",
    namespace: vnet.namespace || "—",
    profile: vnet.profile || "—",
    health: (vnet.health || {}).label || "—",
    oper: operSummaryText(summary.oper || {}),
    evpn_routes: summary.evpn_prefix_routes || 0,
    bridge_domain: fields.bridge_domain || "—",
    router: fields.router || "—",
    bd_evi: fields.bd_evi || "—",
    bd_vni: fields.bd_vni || "—",
    router_evi: fields.router_evi || "—",
    router_vni: fields.router_vni || "—",
    vlan_ids: fields.vlan_ids || "—",
    irb_names: fields.irb_names || "—",
    irb_ips: fields.irb_ips || "—",
    routed_ips: fields.routed_ips || "—",
    esi: fields.esi || "—",
    route_targets: fields.route_targets || "—",
    evpn_prefixes: fields.evpn_prefixes || "—",
  };
  kinds.forEach((k) => { out[k] = counts[k] ?? byKind[k] ?? 0; });
  return out;
}

const SERVICE_DIFF_FIELDS = [
  { key: "namespace", label: "Namespace" },
  { key: "profile", label: "Profile" },
  { key: "health", label: "Health" },
  { key: "bridge_domain", label: "Bridge domain" },
  { key: "router", label: "Router" },
  { key: "bd_evi", label: "BD EVI" },
  { key: "bd_vni", label: "BD VNI" },
  { key: "router_evi", label: "Router EVI" },
  { key: "router_vni", label: "Router VNI" },
  { key: "vlan_ids", label: "VLAN IDs" },
  { key: "irb_names", label: "IRB names" },
  { key: "irb_ips", label: "IRB IP prefixes" },
  { key: "routed_ips", label: "Routed IP prefixes" },
  { key: "esi", label: "ESI" },
  { key: "route_targets", label: "Route targets" },
  { key: "evpn_prefixes", label: "EVPN prefixes" },
  { key: "BridgeDomain", label: "BridgeDomain count" },
  { key: "Router", label: "Router count" },
  { key: "VLAN", label: "VLAN count" },
  { key: "IRB", label: "IRB count" },
  { key: "RoutedInterface", label: "RoutedInterface count" },
  { key: "BridgeInterface", label: "BridgeInterface count" },
  { key: "evpn_routes", label: "EVPN route count" },
  { key: "oper", label: "Oper summary" },
];

function renderServiceComparePanel(vnets, selectedNames) {
  const panel = document.createElement("div");
  panel.className = "card-compare-panel service-compare-panel hidden";
  const headers = ["Service", "Namespace", "Profile", "Health", "BD EVI", "BD VNI", "Router EVI", "Router VNI", "VLAN IDs", "IRB IPs", "ESI", "BridgeDomain", "Router", "EVPN routes", "Oper summary"];
  const rows = vnets.filter((v) => selectedNames.has(v.name)).map((vnet) => {
    const c = serviceCompareCounts(vnet);
    const badge = renderHealthBadge(vnet.health);
    return [c.name, c.namespace, c.profile, badge || c.health, c.bd_evi, c.bd_vni, c.router_evi, c.router_vni, c.vlan_ids, c.irb_ips, c.esi, c.BridgeDomain, c.Router, c.evpn_routes, c.oper];
  });
  panel.appendChild(renderCompareTable(headers, rows));
  return panel;
}

function renderServiceDiffPanel(vnets, selectedNames) {
  const items = vnets.filter((v) => selectedNames.has(v.name));
  const wrap = document.createElement("div");
  wrap.className = "card-diff-panel-wrap hidden";
  wrap.appendChild(renderDiffPanel(SERVICE_DIFF_FIELDS, items, serviceCompareCounts));
  return wrap;
}

function refreshServiceComparePanel(root) {
  const state = getServiceRootState(root);
  const vnets = root._serviceData || [];
  const oldCompare = root.querySelector(".service-compare-panel");
  if (!oldCompare) return;
  const panel = renderServiceComparePanel(vnets, state.compare);
  panel.classList.toggle("hidden", !state.compareView || state.compare.size < 2);
  oldCompare.replaceWith(panel);
  const diffPanel = renderServiceDiffPanel(vnets, state.compare);
  diffPanel.classList.toggle("hidden", !state.compareView || !state.diffView || state.compare.size < 2);
  mountDiffPanel(root, diffPanel, ".service-compare-panel");
}

function applyServiceCardLayout(root) {
  applyCardCompareLayout(root, {
    classPrefix: "service",
    rootClass: "service-cards",
    cardSelector: ".service-card.vnet-card",
    itemKeyAttr: "data-vnet-name",
    refreshComparePanel: refreshServiceComparePanel,
  });
}

function renderServiceToolbar(root) {
  const state = getServiceRootState(root);
  return createCompareToolbar(root, {
    classPrefix: "service",
    hint: "Check Compare on 2+ services to compare side-by-side",
    onCompare: () => {
      if (state.compare.size < 2) return;
      state.compareView = true;
      state.diffView = false;
      applyServiceCardLayout(root);
    },
    onBack: () => {
      state.compareView = false;
      state.diffView = false;
      applyServiceCardLayout(root);
    },
    onRunDiff: () => {
      state.diffView = !state.diffView;
      applyServiceCardLayout(root);
      if (state.diffView) {
        requestAnimationFrame(() => {
          root.querySelector(".card-diff-panel-wrap:not(.hidden)")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
        });
      }
    },
  });
}

function renderComponentChips(items, kind) {
  const list = document.createElement("div");
  list.className = "service-chip-list drill-host";
  (items || []).forEach((c) => {
    const bits = [c.name];
    if (c.status && c.status !== "—") bits.push(c.status);
    if (c.health && c.health !== "?") bits.push(c.health);
    list.appendChild(makeDrillableChip(bits.join(" · "), c, kind));
  });
  return list;
}

function renderResourceCards(display) {
  if (!display) return null;
  if (display.type === "service_cards") return renderServiceCards(display);
  if (display.type === "fabric_cards") return renderFabricCards(display);
  if (display.type === "interconnect_cards") return renderInterconnectCards(display);
  if (display.type === "resource_detail_cards") return renderResourceDetailCards(display);
  if (display.type === "cr_list_cards") return renderCrListCards(display);
  return null;
}


function renderCrListCards(display) {
  if (!display || display.type !== "cr_list_cards") return null;
  const compareEnabled = crListSupportsCompare(display);
  const root = document.createElement("div");
  root.className = "service-cards cr-list-cards drill-host";
  root._crListDisplay = display;
  root._crListData = display.all_cards || display.cards || [];

  let toolbar;
  if (compareEnabled) {
    toolbar = createCompareToolbar(root, {
      classPrefix: "cr-list",
      hint: "Select 2+ nodes to compare",
      onCompare: () => {
        const state = getCardCompareState(root);
        if (state.compare.size < 2) return;
        state.compareView = true;
        state.diffView = false;
        applyCrListCardLayout(root);
      },
      onBack: () => {
        const state = getCardCompareState(root);
        state.compareView = false;
        state.diffView = false;
        applyCrListCardLayout(root);
      },
      onRunDiff: () => {
        const state = getCardCompareState(root);
        state.diffView = !state.diffView;
        applyCrListCardLayout(root);
        if (state.diffView) {
          requestAnimationFrame(() => {
            root.querySelector(".card-diff-panel-wrap:not(.hidden)")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
          });
        }
      },
    });
    toolbar.classList.add("cr-list-toolbar");
  } else {
    toolbar = document.createElement("div");
    toolbar.className = "cr-list-toolbar card-compare-toolbar";
    const hint = document.createElement("span");
    hint.className = "card-toolbar-hint";
    const total = display.total_count || (display.cards || []).length;
    const shown = display.shown_count || (display.cards || []).length;
    hint.textContent = display.truncated
      ? `Showing ${shown} of ${total}. Filter below or show all.`
      : `${total} resource(s). Filter by name or click View detail.`;
    toolbar.appendChild(hint);
  }
  const filterInput = document.createElement("input");
  filterInput.type = "search";
  filterInput.className = "cr-list-filter";
  filterInput.placeholder = "Filter by name…";
  filterInput.setAttribute("aria-label", "Filter resources by name");
  toolbar.appendChild(filterInput);
  if (display.truncated && (display.all_cards || []).length) {
    const showAllBtn = document.createElement("button");
    showAllBtn.type = "button";
    showAllBtn.className = "card-toolbar-btn cr-list-show-all-btn";
    showAllBtn.textContent = `Show all ${display.total_count || (display.cards || []).length}`;
    showAllBtn.addEventListener("click", () => {
      display.cards = display.all_cards || display.cards;
      display.truncated = false;
      display.shown_count = display.cards.length;
      root._crListData = display.cards;
      const parent = root.parentElement;
      const fresh = renderCrListCards(display);
      if (parent && fresh) parent.replaceChild(fresh, root);
    });
    toolbar.appendChild(showAllBtn);
  }
  root.appendChild(toolbar);

  if (compareEnabled) {
    root.appendChild(renderCrListComparePanel(root._crListData, new Set()));
    root.appendChild(renderCrListDiffPanel(root._crListData, new Set()));
  }

  const grid = document.createElement("div");
  grid.className = "cr-list-cards-grid resource-cards-grid";
  root.appendChild(grid);

  function paintCards(items) {
    grid.innerHTML = "";
    for (const item of items) {
      const itemKey = compareEnabled ? crListItemKey(item) : null;
      const card = document.createElement("article");
      card.className = "service-card cr-list-card";
      if (isTopoNodeCrListItem(item)) {
        const accent = crListSyncAccent(item);
        if (accent && accent !== "neutral") card.classList.add(`sync-accent-${accent}`);
      }
      card.dataset.resourceName = (item.name || "").toLowerCase();
      if (itemKey) card.dataset.crListKey = itemKey;
      const header = document.createElement("header");
      header.className = "resource-detail-header";
      if (isTopoNodeCrListItem(item)) header.classList.add("cr-list-node-header");
      if (compareEnabled) {
        header.appendChild(createCompareCheckbox(root, itemKey, {
          classPrefix: "cr-list",
          onChange: () => applyCrListCardLayout(root),
        }));
      }
      const titleWrap = document.createElement("div");
      titleWrap.className = "resource-detail-title-wrap";
      const title = document.createElement("h4");
      title.className = "resource-detail-title";
      title.textContent = item.name || "—";
      const meta = document.createElement("div");
      meta.className = "resource-detail-subtitle";
      meta.textContent = `${item.kind || display.kind || ""} · ${item.namespace || "—"}`;
      titleWrap.appendChild(title);
      titleWrap.appendChild(meta);
      header.appendChild(titleWrap);
      if (crListShouldShowHealthBadge(item)) {
        const badge = renderHealthBadge(item.health);
        if (badge) header.appendChild(badge);
      }
      card.appendChild(header);
      const nodeStateBox = isTopoNodeCrListItem(item) ? item.node_state_box : null;
      if (nodeStateBox) {
        const stateRow = document.createElement("div");
        stateRow.className = "cr-list-node-state-row";
        stateRow.appendChild(renderNodeStateBox(nodeStateBox));
        card.appendChild(stateRow);
      }
      const chips = renderStatusChips(item.chips);
      if (chips) {
        chips.className = "status-chip-grid";
        card.appendChild(chips);
      }
      const actions = document.createElement("div");
      actions.className = "cr-list-card-actions card-header-actions";
      const resourceType = resourceTypeForItem(item, display.kind);
      const resName = item.name;
      if (resourceType && resName && resName !== "—") {
        actions.appendChild(createCardActions({
          resourceType,
          name: resName,
          onShowDetails: () => drillDownResource(resourceType, resName, actions),
        }));
      } else {
        const drillBtn = makeDrillableChip("View detail", item, display.kind);
        drillBtn.className = "service-chip drillable drill-primary";
        actions.appendChild(drillBtn);
      }
      card.appendChild(actions);
      grid.appendChild(card);
    }
    if (!items.length) {
      const empty = document.createElement("p");
      empty.className = "muted cr-list-empty";
      empty.textContent = "No names match your filter.";
      grid.appendChild(empty);
    }
  }

  paintCards(display.cards || []);
  const allItems = display.all_cards || display.cards || [];
  const namespaces = [...new Set(allItems.map((i) => i.namespace).filter(Boolean))].sort();
  const nsSelect = document.createElement("select");
  nsSelect.className = "cr-list-filter cr-list-filter-ns";
  nsSelect.innerHTML = "<option value=\"\">All namespaces</option>" +
    namespaces.map((n) => `<option value="${escapeHtml(n)}">${escapeHtml(n)}</option>`).join("");
  toolbar.appendChild(nsSelect);
  const operSelect = document.createElement("select");
  operSelect.className = "cr-list-filter cr-list-filter-oper";
  operSelect.innerHTML = [
    "<option value=\"\">All oper states</option>",
    "<option value=\"up\">Oper up / healthy</option>",
    "<option value=\"down\">Oper down / failed</option>",
    "<option value=\"degraded\">Degraded / warning</option>",
  ].join("");
  toolbar.appendChild(operSelect);

  function cardOperTone(item) {
    const label = String(item?.health?.label || "").toLowerCase();
    const chips = item?.chips || [];
    const operChip = chips.find((c) => String(c.label || "").toLowerCase().startsWith("oper"));
    const text = (operChip?.value || label || "").toLowerCase();
    if (text.includes("down") || text.includes("fail") || text.includes("error")) return "down";
    if (text.includes("degraded") || text.includes("warn") || text.includes("partial")) return "degraded";
    if (text.includes("up") || text.includes("ready") || text.includes("healthy") || text.includes("active")) return "up";
    return "";
  }

  function applyListFilters() {
    const q = filterInput.value.trim().toLowerCase();
    const ns = (nsSelect.value || "").trim().toLowerCase();
    const oper = (operSelect.value || "").trim().toLowerCase();
    let pool = allItems;
    if (ns) pool = pool.filter((item) => String(item.namespace || "").toLowerCase() === ns);
    if (oper) pool = pool.filter((item) => cardOperTone(item) === oper);
    if (q) pool = pool.filter((item) => String(item.name || "").toLowerCase().includes(q));
    paintCards(pool);
  }

  filterInput.addEventListener("input", applyListFilters);
  nsSelect.addEventListener("change", applyListFilters);
  operSelect.addEventListener("change", applyListFilters);

  if (compareEnabled) {
    getCardCompareState(root);
    applyCrListCardLayout(root);
  }
  return root;
}

function renderFabricCards(display) {
  if (!display || display.type !== "fabric_cards") return null;
  const isDetail = display.display_mode === "cards_detail";
  const fabrics = display.fabrics || [];
  const root = document.createElement("div");
  root.className = "service-cards fabric-cards" + (isDetail ? " detail" : "");
  root._fabricData = fabrics;
  root.appendChild(renderFabricToolbar(root));
  root.appendChild(renderFabricComparePanel(fabrics, new Set()));
  root.appendChild(renderFabricDiffPanel(fabrics, new Set()));
  const grid = document.createElement("div");
  grid.className = "fabric-cards-grid resource-cards-grid";
  for (const fabric of fabrics) {
    const card = document.createElement("article");
    card.className = "service-card fabric-card" + (isDetail ? " fabric-card-detail" : "");
    card.dataset.fabricName = fabric.name || "";
    const collapsed = document.createElement("button");
    collapsed.type = "button";
    collapsed.className = "fabric-card-collapsed-row";
    collapsed.addEventListener("click", () => setFabricFocus(root, fabric.name));
    const collapsedName = document.createElement("span");
    collapsedName.className = "fabric-collapsed-name";
    collapsedName.textContent = fabric.name || "—";
    collapsed.appendChild(collapsedName);
    const collapsedBadge = renderHealthBadge(fabric.health);
    if (collapsedBadge) collapsed.appendChild(collapsedBadge);
    card.appendChild(collapsed);
    const fullContent = document.createElement("div");
    fullContent.className = "fabric-card-full";
    const header = document.createElement("header");
    header.className = "resource-detail-header fabric-card-header";
    header.appendChild(createCompareCheckbox(root, fabric.name, {
      classPrefix: "fabric",
      onChange: () => applyFabricCardLayout(root),
    }));
    const titleWrap = document.createElement("div");
    titleWrap.className = "resource-detail-title-wrap";
    const title = document.createElement("h4");
    title.className = "resource-detail-title";
    title.textContent = fabric.name || "—";
    const meta = document.createElement("div");
    meta.className = "resource-detail-subtitle";
    meta.textContent = fabric.namespace || "—";
    titleWrap.appendChild(title);
    titleWrap.appendChild(meta);
    header.appendChild(titleWrap);
    const badge = renderHealthBadge(fabric.health);
    if (badge) header.appendChild(badge);
    if (fabric.name && fabric.name !== "—") {
      header.appendChild(createCardActions({
        resourceType: "fabric",
        name: fabric.name,
        onShowDetails: (btn) => {
          setFabricFocus(root, fabric.name);
          drillDownResource("fabric", fabric.name, btn);
        },
      }));
    }
    fullContent.appendChild(header);
    const chips = renderStatusChips(fabric.chips);
    if (chips) {
      chips.className = "status-chip-grid";
      fullContent.appendChild(chips);
    }
    const body = document.createElement("div");
    body.className = "service-card-body fabric-sections";
    const byKind = {};
    for (const c of fabric.components || []) {
      const k = c.kind || "Other";
      if (!byKind[k]) byKind[k] = [];
      byKind[k].push(c);
    }
    const compTotal = (fabric.components || []).length;
    if (compTotal) {
      const summaryLine = document.createElement("div");
      summaryLine.className = "fabric-summary-line";
      summaryLine.textContent = `${compTotal} component(s) across ${Object.keys(byKind).length} type(s)`;
      body.appendChild(summaryLine);
    }
    for (const [kind, items] of Object.entries(byKind)) {
      const chipList = renderComponentChips(items, kind);
      const section = createCollapsibleSection(kind, items.length, chipList, { open: false, kindClass: fabricKindClass(kind) });
      body.appendChild(section);
    }
    fullContent.appendChild(body);
    card.appendChild(fullContent);
    grid.appendChild(card);
    bindFabricAccordionSingleOpen(card, root);
  }
  root.appendChild(grid);
  getFabricRootState(root);
  if (isDetail && fabrics.length === 1 && fabrics[0].name) {
    setFabricFocus(root, fabrics[0].name);
  } else {
    applyFabricCardLayout(root);
  }
  return root;
}

function renderResourceDetailCards(display) {
  if (!display || display.type !== "resource_detail_cards") return null;
  const card = document.createElement("article");
  card.className = "service-card resource-detail-card detail";
  const header = document.createElement("header");
  header.className = "resource-detail-header";
  const titleWrap = document.createElement("div");
  titleWrap.className = "resource-detail-title-wrap";
  const title = document.createElement("h4");
  title.className = "resource-detail-title";
  title.textContent = display.name || display.title || "—";
  const meta = document.createElement("div");
  meta.className = "resource-detail-subtitle";
  meta.textContent = `${display.kind || ""} · ${display.namespace || "—"}`;
  titleWrap.appendChild(title);
  titleWrap.appendChild(meta);
  header.appendChild(titleWrap);
  const badge = renderHealthBadge(display.health);
  if (badge) header.appendChild(badge);
  card.appendChild(header);
  const chips = renderStatusChips(display.chips);
  if (chips) {
    chips.className = "status-chip-grid";
    card.appendChild(chips);
  }
  for (const section of display.sections || []) {
    const list = document.createElement("div");
    list.className = "status-chip-grid section-grid";
    (section.items || []).forEach((item) => {
      const chip = document.createElement("span");
      chip.className = `status-chip tone-${item.tone || "neutral"}`;
      chip.textContent = `${item.label}: ${item.value}`;
      list.appendChild(chip);
    });
    const sec = createCollapsibleSection(
      section.title || "Details",
      (section.items || []).length,
      list,
      { open: section.default_open === true, kindClass: sectionKindClass(section.title) },
    );
    card.appendChild(sec);
  }
  const root = document.createElement("div");
  root.className = "service-cards detail resource-detail-root";
  root.appendChild(card);
  return root;
}

function renderServiceCards(display) {
  if (!display || display.type !== "service_cards") return null;
  const vnets = display.vnets || [];
  const root = document.createElement("div");
  root.className = "service-cards" + (display.display_mode === "cards_detail" ? " detail" : "");
  root._serviceData = vnets;
  root.appendChild(renderServiceToolbar(root));
  root.appendChild(renderServiceComparePanel(vnets, new Set()));
  root.appendChild(renderServiceDiffPanel(vnets, new Set()));
  const grid = document.createElement("div");
  grid.className = "service-cards-grid resource-cards-grid";

  for (const vnet of vnets) {
    const card = document.createElement("article");
    card.className = "service-card vnet-card";
    card.dataset.vnetName = vnet.name || "";
    const profile = (vnet.profile || "—").toLowerCase().replace(/[^a-z0-9+]+/g, "-");
    card.dataset.profile = profile;

    const header = document.createElement("header");
    header.className = "service-card-header resource-detail-header";
    header.appendChild(createCompareCheckbox(root, vnet.name, {
      classPrefix: "service",
      onChange: () => applyServiceCardLayout(root),
    }));
    const titleWrap = document.createElement("div");
    titleWrap.className = "resource-detail-title-wrap";
    const title = document.createElement("h4");
    title.className = "service-card-title resource-detail-title";
    title.textContent = vnet.name || "—";
    const meta = document.createElement("div");
    meta.className = "service-card-meta resource-detail-subtitle";
    meta.textContent = `${vnet.namespace || "—"} · ${vnet.profile || "—"}`;
    titleWrap.appendChild(title);
    titleWrap.appendChild(meta);
    if (vnet.active_nodes?.length) {
      const nodesMeta = document.createElement("div");
      nodesMeta.className = "service-card-nodes resource-detail-subtitle";
      nodesMeta.textContent = `Active on: ${vnet.active_nodes.join(", ")}`;
      titleWrap.appendChild(nodesMeta);
    }
    header.appendChild(titleWrap);
    const badge = renderHealthBadge(vnet.health);
    if (badge) header.appendChild(badge);
    if (vnet.name && vnet.name !== "—") {
      header.appendChild(createCardActions({
        resourceType: resourceTypeForItem(vnet, "VirtualNetwork"),
        name: vnet.name,
      }));
    }
    card.appendChild(header);
    const chips = renderStatusChips(vnet.chips);
    if (chips) {
      chips.className = "status-chip-grid";
      card.appendChild(chips);
    }

    const body = document.createElement("div");
    body.className = "service-card-body";
    const byKind = {};
    for (const c of vnet.components || []) {
      const k = c.kind || "Other";
      if (!byKind[k]) byKind[k] = [];
      byKind[k].push(c);
    }
    for (const [kind, items] of Object.entries(byKind)) {
      const group = document.createElement("div");
      group.className = "service-chip-group";
      const label = document.createElement("span");
      label.className = `service-chip-kind chip-${serviceKindClass(kind)}`;
      label.textContent = kind;
      group.appendChild(label);
      const list = document.createElement("div");
      list.className = "service-chip-list";
      list.className = "service-chip-list drill-host";
      items.forEach((c) => {
        const bits = [c.name];
        const ipPrefix = serviceComponentIpPrefix(c);
        if (ipPrefix && ipPrefix !== "—") bits.push(ipPrefix);
        if (c.evi && c.evi !== "—") bits.push(`EVI ${c.evi}`);
        if (c.vni && c.vni !== "—") bits.push(`VNI ${c.vni}`);
        if (shouldShowVlanId(c)) bits.push(`VLAN ${c.vlan_id}`);
        if (c.active_nodes?.length) bits.push(`nodes ${c.active_nodes.join(", ")}`);
        if (c.status && c.status !== "—") bits.push(c.status);
        if (c.evpn_ip_prefix_count) bits.push(`EVPN ${c.evpn_ip_prefix_count} prefix(es)`);
        list.appendChild(makeDrillableChip(bits.join(" · "), c, kind));
      });
      group.appendChild(list);
      body.appendChild(group);
    }
    card.appendChild(body);
    grid.appendChild(card);
  }
  root.appendChild(grid);

  if ((display.standalone || []).length) {
    const section = document.createElement("section");
    section.className = "service-standalone";
    const h = document.createElement("h5");
    h.className = "service-standalone-title";
    h.textContent = "Standalone components (not in a VirtualNetwork)";
    section.appendChild(h);
    const list = document.createElement("div");
    list.className = "service-chip-list standalone-list";
    list.className = "service-chip-list standalone-list drill-host";
    display.standalone.forEach((c) => {
      const item = { kind: c.kind, name: c.component, resource_type: resourceTypeForItem(c, c.kind), detail: c.detail };
      const chip = makeDrillableChip(`${c.kind} ${c.component}`, item, c.kind);
      chip.classList.add("chip-standalone", `chip-${serviceKindClass(c.kind)}`);
      list.appendChild(chip);
    });
    section.appendChild(list);
    root.appendChild(section);
  }
  getServiceRootState(root);
  applyServiceCardLayout(root);
  return root;
}

function renderDisplayTable(display, rowFlags = null) {
  if (!display || display.type !== "table" || !display.headers?.length) return null;
  const table = document.createElement("table");
  table.className = "chat-table";
  const thead = document.createElement("thead");
  const hr = document.createElement("tr");
  display.headers.forEach((h) => { const th = document.createElement("th"); th.textContent = h; hr.appendChild(th); });
  thead.appendChild(hr);
  table.appendChild(thead);
  const tbody = document.createElement("tbody");
  (display.rows || []).forEach((row, idx) => {
    const tr = document.createElement("tr");
    const flag = rowFlags?.[idx];
    if (flag) tr.className = `eql-row-${flag}`;
    row.forEach((cell) => { const td = document.createElement("td"); td.textContent = cell; tr.appendChild(td); });
    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
  return table;
}

function appendRichBubble(role, content, extraClass = "") {
  const box = $("#chat-messages");
  if (!box) return null;
  const div = document.createElement("div");
  div.className = `chat-bubble ${role} ${extraClass}`.trim();
  const table = renderMarkdownTable(content);
  if (table) {
    div.appendChild(table);
  } else {
    div.innerHTML = escapeHtml(content).replace(/\n/g, "<br>");
  }
  box.appendChild(div);
  box.scrollTop = box.scrollHeight;
  return div;
}

function mergeResultDisplays(result) {
  const tables = result?.formatted_tables || [];
  const trace = result?.tool_trace || [];
  if (!tables.length) return trace;
  const merged = trace.map((entry, i) => ({
    ...entry,
    display: entry.display || tables[i],
  }));
  const shown = new Set(merged.map((entry) => entry.display).filter(Boolean));
  for (const display of tables) {
    if (!display || display.type === "error" || display.type === "text" || shown.has(display)) continue;
    shown.add(display);
    merged.push({ name: "workflow-result", phase: "workflow-result", display });
  }
  return merged;
}

function appendFormattedTables(trace) {
  const box = $("#chat-messages");
  if (!box) return;
  for (const entry of trace || []) {
    const d = entry.display;
    if (!d || d.type === "error") continue;
    const wrap = document.createElement("div");
    wrap.className = "chat-bubble data-view";
    if (d.title) {
      const h = document.createElement("h4");
      h.className = "chat-data-title";
      h.textContent = d.summary ? `${d.title} — ${d.summary}` : d.title;
      wrap.appendChild(h);
    }
    const cards = renderResourceCards(d);
    const table = renderDisplayTable(d);
    if (cards) {
      wrap.appendChild(cards);
    } else if (table) {
      const scroll = document.createElement("div");
      scroll.className = "chat-table-wrap scroll-region";
      scroll.appendChild(table);
      wrap.appendChild(scroll);
    } else if (d.markdown) {
      const p = document.createElement("div");
      p.className = d.report ? "chat-prose cr-report" : "chat-prose";
      p.appendChild(renderDocsMarkdown(d.markdown));
      wrap.appendChild(p);
    }
    box.appendChild(wrap);
  }
  box.scrollTop = box.scrollHeight;
}


function appendToolTrace(trace) {
  const box = $("#chat-messages");
  if (!box) return;
  for (const entry of trace || []) {
    const div = document.createElement("details");
    div.className = "chat-bubble tool";
    const label = entry.error
      ? `Tool ${entry.name} — error`
      : `Tool ${entry.name}`;
    const sum = entry.display?.summary ? ` — ${entry.display.summary}` : "";
    const tracePayload = entry.error_detail ? entry : (entry.result ?? entry);
    const raw = escapeHtml(JSON.stringify(tracePayload, null, 2));
    div.innerHTML = `<summary>${label}${sum}</summary><pre class="raw-json">${raw}</pre>`;
    div.open = Boolean(entry.error);
    box.appendChild(div);
  }
  box.scrollTop = box.scrollHeight;
}

function escapeHtml(s) {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

async function sendChat() {
  if (chatSubmitLock) return sendChatPromise || Promise.resolve();
  chatSubmitLock = true;
  sendChatPromise = _sendChatImpl().finally(() => {
    sendChatPromise = null;
    chatSubmitLock = false;
  });
  return sendChatPromise;
}


function appendSuggestionChips(suggestions) {
  if (!suggestions?.length) return;
  const log = $("#chat-messages");
  if (!log) return;
  const wrap = document.createElement("div");
  wrap.className = "chat-suggestion-chips";
  const label = document.createElement("div");
  label.className = "chat-suggestion-label";
  label.textContent = "Try:";
  wrap.appendChild(label);
  suggestions.forEach((s) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "chat-suggestion-chip";
    btn.textContent = s.command || `show ${s.hint || s.label}`;
    btn.title = s.label || s.hint || "";
    btn.onclick = () => {
      const input = $("#chat-input");
      if (input) {
        input.value = btn.textContent;
        input.focus();
      }
    };
    wrap.appendChild(btn);
  });
  log.appendChild(wrap);
  log.scrollTop = log.scrollHeight;
}

async function _sendChatImpl() {
  const input = $("#chat-input");
  const send = $("#chat-send");
  const text = normalizeRunCommandText((input?.value || "").trim());
  if (!text || send?.disabled || chatInFlight) return;

  const submitKey = `${text}|${JSON.stringify(workflowPending)}|${JSON.stringify(workflowApplied)}`;
  const now = Date.now();
  if (submitKey === lastChatSubmitKey && now - lastChatSubmitAt < 5000) {
    return;
  }
  lastChatSubmitKey = submitKey;
  lastChatSubmitAt = now;

  sanitizeWorkflowChatState();
  chatInFlight = true;
  chatAbortController = new AbortController();
  setChatComposerBusy(true);
  document.getElementById("chat-cancel")?.classList.remove("hidden");
  input.value = "";

  chatHistory.push({ role: "user", content: text });
  const userBubble = appendChatBubble("user", text);
  const thinking = appendChatBubble("assistant", "Thinking…", "thinking");

  try {
    const requestId = `chat-${Date.now()}-${++chatRequestCounter}`;
    const result = await api("/api/chat", {
      method: "POST",
      signal: chatAbortController.signal,
      body: JSON.stringify({
        messages: chatHistory,
        workflow_pending: workflowPending,
        workflow_applied: workflowApplied,
        request_id: requestId,
      }),
    });
    thinking?.remove();
    if (result._deduplicated_request) {
      userBubble?.remove();
      if (chatHistory.length && chatHistory[chatHistory.length - 1]?.role === "user") {
        chatHistory.pop();
      }
      return;
    }
    let assistantContent = result.reply || "";
    const tables = result.formatted_tables || [];
    for (const d of tables) {
      if (d?.type === "cr_list_cards" && d.markdown) {
        assistantContent = d.markdown;
        break;
      }
      if (d?.type === "table" && d.rows?.length) {
        const nameCol = d.headers?.findIndex((h) => /^(name|fabric|router|vn|virtualnetwork)$/i.test(h)) ?? 0;
        const names = d.rows.slice(0, 12).map((r) => r[nameCol >= 0 ? nameCol : 0]).filter(Boolean);
        if (names.length) {
          assistantContent += "\n\nNames: " + names.join(", ");
          if (d.rows.length > 12) assistantContent += ` … (${d.rows.length} total)`;
        }
        break;
      }
    }
    chatHistory.push({ role: "assistant", content: assistantContent });
    if ("workflow_pending" in result) workflowPending = result.workflow_pending;
    if ("workflow_applied" in result) workflowApplied = result.workflow_applied;
    appendFormattedTables(mergeResultDisplays(result));
    if (result.workflow_run_context) {
      rememberWorkflowRun(result.workflow_run_context);
      appendWorkflowRetrieveButton(result.workflow_run_context);
    }
    appendRichBubble("assistant", result.reply || "(no response)");
    if (result.eql_suggestions?.length) {
      appendEqlSuggestionCards(result.eql_suggestions);
    }
    if (result.suggestions?.length) {
      appendSuggestionChips(result.suggestions);
    }
    appendToolTrace(result.tool_trace);
    showFormattedResultOutput(result, false);
    schedulePersistChatUi();
  } catch (e) {
    thinking?.remove();
    if (e?.name === "AbortError") {
      fetch("/api/chat/cancel", { method: "POST", credentials: "same-origin" }).catch(() => {});
      if (chatHistory.length && chatHistory[chatHistory.length - 1]?.role === "user") {
        chatHistory.pop();
      }
      userBubble?.remove();
      appendChatBubble("assistant", "Request cancelled.", "cancelled");
      return;
    }
    appendChatBubble("assistant", e.message, "error");
    showOutput(e.message, true);
  } finally {
    chatInFlight = false;
    chatAbortController = null;
    const s = await api("/api/chat/status").catch(() => ({ configured: false }));
    setChatComposerBusy(false, s.configured);
  }
}

function setChatComposerBusy(inFlight, configured) {
  const send = $("#chat-send");
  const cancel = $("#chat-cancel");
  const hint = $("#chat-hint");
  const actions = document.querySelector(".chat-actions");
  const cfg = configured !== undefined ? configured : !send?.disabled;
  if (send) send.disabled = inFlight || !cfg;
  if (cancel) {
    cancel.classList.toggle("hidden", !inFlight);
    cancel.disabled = !inFlight;
    cancel.setAttribute("aria-hidden", inFlight ? "false" : "true");
  }
  if (actions) actions.classList.toggle("chat-actions-busy", inFlight);
  if (hint) hint.textContent = inFlight ? "Working… click Cancel or wait" : "Enter to send · Shift+Enter for newline";
}

function bindChatComposerOnce() {
  const send = $("#chat-send");
  const input = $("#chat-input");
  if (!send || !input || send.dataset.chatBound === "1") return;
  send.dataset.chatBound = "1";
  input.dataset.chatBound = "1";
  send.addEventListener("click", (e) => {
    e.preventDefault();
    sendChat().catch(() => {});
  });
  const cancel = $("#chat-cancel");
  cancel?.addEventListener("click", (e) => {
    e.preventDefault();
    if (chatAbortController) chatAbortController.abort();
  });
  input.addEventListener("keydown", (e) => {
    if (e.repeat) return;
    const list = $("#chat-prompt-suggest");
    const suggestOpen = list && !list.classList.contains("hidden");
    if (suggestOpen) {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        movePromptSuggest(1);
        return;
      }
      if (e.key === "ArrowUp") {
        e.preventDefault();
        movePromptSuggest(-1);
        return;
      }
      if (e.key === "Escape") {
        e.preventDefault();
        hidePromptSuggest();
        return;
      }
      if (e.key === "Tab" || e.key === "Enter") {
        if (acceptPromptSuggest()) {
          e.preventDefault();
          e.stopImmediatePropagation();
          return;
        }
      }
    }
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      e.stopImmediatePropagation();
      sendChat().catch(() => {});
    }
  });
}

if (!window.__edaMcpChatBound) {
  window.__edaMcpChatBound = true;
  bindChatComposerOnce();
  $("#chat-clear")?.addEventListener("click", () => {
    chatHistory = [];
    const runCtx = workflowRunContextFromPayload(payload);
    if (runCtx) rememberWorkflowRun(runCtx);
    workflowPending = null;
    workflowApplied = null;
    clearPersistedChatUi();
    const box = $("#chat-messages");
    if (box) {
      box.innerHTML = `<div class="chat-bubble assistant"><p>Ask about your EDA cluster, transactions, MCP tools, or external docs. I can call MCP tools and search the web.</p></div>`;
    }
  });
}


// --- VirtualNetwork templates UI ---
let vnetTemplateSchema = null;
let selectedVnetProfile = "l2-only";
let vnetWorkflowPending = null;
let vnetTemplateOptions = { filter: [], qos: [], egress_qos: [] };
let vnetActionInFlight = false;

const VNET_HIDDEN_FIELDS = new Set([
  "evi_pool",
  "vni_pool",
  "tunnel_index_pool",
  "mac_learning_enabled",
  "router_type",
  "bd_type",
]);

function vnetSchemaWithoutHiddenFields(schema) {
  if (!schema) return schema;
  const out = { ...schema, sections: { ...schema.sections } };
  for (const [key, section] of Object.entries(out.sections || {})) {
    if (!section?.fields) continue;
    out.sections[key] = {
      ...section,
      fields: section.fields.filter((f) => !VNET_HIDDEN_FIELDS.has(f.name)),
    };
  }
  if (Array.isArray(out.profiles)) {
    out.profiles = out.profiles.map((p) => {
      const rwu = p.required_when_used;
      if (!rwu) return p;
      const cleaned = {};
      for (const [sec, reqs] of Object.entries(rwu)) {
        const kept = (reqs || []).filter((r) => !VNET_HIDDEN_FIELDS.has(r));
        if (kept.length) cleaned[sec] = kept;
      }
      return { ...p, required_when_used: cleaned };
    });
  }
  return out;
}

const VNET_FIELD_LABELS = {
  name: "Name",
  namespace: "Namespace",
  vlan_filter: "VLAN Filter (ingress)",
  vlan_qos: "VLAN QoS (ingress)",
  vlan_egress_filter: "VLAN Filter (egress)",
  vlan_egress_qos: "VLAN QoS (egress)",
  irb_filter: "IRB Filter (ingress)",
  irb_qos: "IRB QoS (ingress)",
  irb_egress_filter: "IRB Filter (egress)",
  irb_egress_qos: "IRB QoS (egress)",
  routed_filter: "Routed Filter (ingress)",
  routed_qos: "Routed QoS (ingress)",
  routed_egress_filter: "Routed Filter (egress)",
  routed_egress_qos: "Routed QoS (egress)",
  interface_selectors: "Interface selectors (comma-separated)",
  vlan_id: "VLAN ID",
  router_id: "Router ID",
  ipv4_prefix: "IPv4 prefix",
  ipv6_prefix: "IPv6 prefix",
  interface: "Fabric interface ref",
  routed_vlan_id: "Routed VLAN ID",
  bd_name: "Bridge domain name",
  router_name: "Router name",
  irb_name: "IRB name",
  overlay_protocol: "Overlay routing protocol",
  static_route_prefix: "Static route prefix",
  static_route_nexthop: "Static route next-hop",
  static_route_name: "Static route name",
  bgp_local_as: "BGP local AS",
  bgp_peer_as: "BGP peer AS",
  bgp_peer_ip: "BGP peer IP",
  bgp_group_name: "BGP group name",
  bgp_peer_name: "BGP peer name",
  ospf_area_id: "OSPF area ID",
  ospf_interface_type: "OSPF interface type",
  ospf_instance_name: "OSPF instance name",
  ospf_area_name: "OSPF area name",
  ospf_interface_name: "OSPF interface name",
};

function vnetFieldVisible(field, formValues, profileId) {
  const showWhen = field.show_when;
  if (!showWhen) return true;
  if (showWhen.profile && showWhen.profile !== profileId) return false;
  for (const [key, expected] of Object.entries(showWhen)) {
    if (key === "profile") continue;
    const actual = formValues[key] ?? "";
    if (Array.isArray(expected)) {
      if (!expected.includes(actual)) return false;
    } else if (String(actual) !== String(expected)) {
      return false;
    }
  }
  return true;
}

function vnetFieldsForProfile(schema, profileId, formValues = {}) {
  const fields = [];
  const meta = schema?.sections?.metadata?.required || [];
  for (const f of meta) {
    if (f.name === "profile") continue;
    fields.push({ ...f, section: "metadata", required: true });
  }
  for (const [sectionKey, section] of Object.entries(schema?.sections || {})) {
    if (sectionKey === "metadata") continue;
    if (!section.profiles?.includes(profileId)) continue;
    for (const f of section.fields || []) {
      const required = Boolean(
        f.required_when_enabled
        || (f.required_for && f.required_for.includes(profileId))
        || (sectionKey === "irb" && ["l2-irb", "l2-irb-routed"].includes(profileId) && f.name === "ipv4_prefix")
        || (sectionKey === "routed_interface" && ["l3-routed-only", "l2-irb-routed"].includes(profileId) && ["interface", "ipv4_prefix"].includes(f.name))
        || (sectionKey === "router" && profileId === "l2-irb-routed" && f.name === "router_id")
        || (sectionKey === "bridge_domain" && ["l2-only", "l2-irb", "l2-irb-routed"].includes(profileId) && f.name === "bd_name")
      );
      const fieldDef = { ...f, section: sectionKey, required };
      if (vnetFieldVisible(fieldDef, formValues, profileId)) {
        fields.push(fieldDef);
      }
    }
  }
  const seen = new Set();
  return fields.filter((f) => {
    if (seen.has(f.name)) return false;
    seen.add(f.name);
    return true;
  });
}



function populateNamespaceSelect(select, selectedValue = "", required = true) {
  select.innerHTML = "";
  const blank = document.createElement("option");
  blank.value = "";
  blank.textContent = required ? "— select —" : "(none)";
  select.appendChild(blank);
  for (const name of cachedNamespaces || []) {
    const opt = document.createElement("option");
    opt.value = name;
    opt.textContent = name;
    select.appendChild(opt);
  }
  if (selectedValue) select.value = selectedValue;
}

async function loadVnetDropdownOptions(namespace) {
  const ns = (namespace || "").trim();
  const kinds = ["filter", "qos", "egress_qos"];
  const results = await Promise.all(
    kinds.map((kind) => api(`/api/templates/virtualnetwork/options?kind=${encodeURIComponent(kind)}&namespace=${encodeURIComponent(ns)}`).catch(() => ({ options: [] })))
  );
  vnetTemplateOptions = {
    filter: results[0]?.options || [],
    qos: results[1]?.options || [],
    egress_qos: results[2]?.options || [],
  };
}

function populateVnetDropdown(select, field, selectedValue = "") {
  select.innerHTML = "";
  const blank = document.createElement("option");
  blank.value = "";
  blank.textContent = field.required ? "— select —" : "(none)";
  select.appendChild(blank);
  const kind = field.options_kind || field.name;
  const options = vnetTemplateOptions[kind] || vnetTemplateOptions[field.name] || [];
  for (const name of options) {
    const opt = document.createElement("option");
    opt.value = name;
    opt.textContent = name;
    select.appendChild(opt);
  }
  if (selectedValue) select.value = selectedValue;
}

function renderVnetProfileCards() {
  const wrap = $("#vnet-profile-cards");
  if (!wrap || !vnetTemplateSchema) return;
  wrap.innerHTML = "";
  for (const p of vnetTemplateSchema.profiles || []) {
    const card = document.createElement("button");
    card.type = "button";
    card.className = `template-profile-card${p.id === selectedVnetProfile ? " active" : ""}`;
    card.innerHTML = `<h4>${escapeHtml(p.title || p.id)}</h4><p>${escapeHtml(p.description || "")}</p><p class="muted" style="margin-top:0.35rem;font-size:0.75rem">${escapeHtml(p.template || p.id)}</p>`;
    card.onclick = () => {
      selectedVnetProfile = p.id;
      renderVnetProfileCards();
      renderVnetTemplateForm();
    };
    wrap.appendChild(card);
  }
}

function renderVnetTemplateForm() {
  const form = $("#vnet-template-form");
  if (!form || !vnetTemplateSchema) return;
  const prev = Object.fromEntries(new FormData(form).entries());
  const fields = vnetFieldsForProfile(vnetTemplateSchema, selectedVnetProfile, prev);
  form.innerHTML = "";
  for (const f of fields) {
    const label = document.createElement("label");
    label.className = f.name === "interface_selectors" ? "field-wide" : "";
    const title = VNET_FIELD_LABELS[f.name] || f.name.replace(/_/g, " ");
    label.innerHTML = `${escapeHtml(title)}${f.required ? " <span class=\"required-asterisk\">*</span>" : ""}`;
    const readOnly = f.editable === false;
    if (f.type === "namespace" || f.name === "namespace") {
      const select = document.createElement("select");
      select.name = f.name;
      if (readOnly) select.disabled = true;
      populateNamespaceSelect(select, prev[f.name] || "", f.required);
      label.appendChild(select);
    } else if (f.type === "dropdown") {
      const select = document.createElement("select");
      select.name = f.name;
      if (readOnly) select.disabled = true;
      if (Array.isArray(f.enum) && f.enum.length) {
        select.innerHTML = "";
        for (const optVal of f.enum) {
          const opt = document.createElement("option");
          opt.value = optVal;
          opt.textContent = optVal;
          select.appendChild(opt);
        }
        if (prev[f.name]) select.value = prev[f.name];
        else if (f.default) select.value = f.default;
      } else {
        populateVnetDropdown(select, f, prev[f.name] || "");
      }
      label.appendChild(select);
    } else {
      const input = document.createElement("input");
      input.name = f.name;
      input.placeholder = f.example || f.default || "";
      if (f.type === "integer") input.type = "number";
      if (readOnly) input.readOnly = true;
      if (prev[f.name]) input.value = prev[f.name];
      label.appendChild(input);
    }
    if (readOnly) label.classList.add("field-readonly");
    form.appendChild(label);
  }
  const confirmBtn = $("#vnet-confirm-apply");
  if (confirmBtn) confirmBtn.disabled = true;
  vnetWorkflowPending = null;
}

function collectVnetTemplateArgs() {
  const form = $("#vnet-template-form");
  const args = { profile: selectedVnetProfile };
  if (!form) return args;
  for (const el of form.querySelectorAll("input, select, textarea")) {
    if (!el.name || el.disabled || el.readOnly) continue;
    const value = String(el.value || "").trim();
    if (value) args[el.name] = value;
  }
  return args;
}

function setVnetTemplateResult(text, isError = false) {
  const el = $("#vnet-template-result");
  if (el) {
    el.textContent = typeof text === "string" ? text : JSON.stringify(text, null, 2);
    el.style.color = isError ? "var(--err)" : "var(--text)";
  }
  showOutput(text, isError);
}

async function loadVnetTemplates() {
  await loadEqlNamespaces();
  const rawSchema = await api("/api/templates/virtualnetwork");
  vnetTemplateSchema = vnetSchemaWithoutHiddenFields(rawSchema);
  if (!selectedVnetProfile && vnetTemplateSchema.profiles?.length) {
    selectedVnetProfile = vnetTemplateSchema.profiles[0].id;
  }
  renderVnetProfileCards();
  renderVnetTemplateForm();
  const ns = $("#vnet-template-form [name=namespace]")?.value || "";
  await loadVnetDropdownOptions(ns);
  renderVnetTemplateForm();
}

async function previewVnetTemplate() {
  const args = collectVnetTemplateArgs();
  setVnetTemplateResult("Building preview…");
  const result = await api("/api/templates/virtualnetwork/preview", {
    method: "POST",
    body: JSON.stringify(args),
  });
  setVnetTemplateResult(result.cr || result);
}

async function dryRunVnetTemplate() {
  if (vnetActionInFlight) return;
  vnetActionInFlight = true;
  const dryBtn = $("#vnet-dry-run");
  if (dryBtn) dryBtn.disabled = true;
  try {
    const args = collectVnetTemplateArgs();
    setVnetTemplateResult("Submitting dry-run…");
    const result = await api("/api/templates/virtualnetwork/dry-run", {
      method: "POST",
      body: JSON.stringify(args),
    });
    vnetWorkflowPending = result.workflow_pending || null;
    const confirmBtn = $("#vnet-confirm-apply");
    if (confirmBtn) confirmBtn.disabled = !vnetWorkflowPending;
    const summary = result.reply || result.summary || result;
    setVnetTemplateResult(summary);
    if (result.formatted_tables?.length || result.tool_trace?.length) {
      appendFormattedTables(mergeResultDisplays(result));
    }
  } finally {
    vnetActionInFlight = false;
    if (dryBtn) dryBtn.disabled = false;
  }
}

async function confirmVnetTemplate() {
  if (!vnetWorkflowPending || vnetActionInFlight) return;
  vnetActionInFlight = true;
  const confirmBtn = $("#vnet-confirm-apply");
  if (confirmBtn) confirmBtn.disabled = true;
  setVnetTemplateResult("Applying transaction…");
  try {
    const result = await api("/api/templates/virtualnetwork/confirm", {
      method: "POST",
      body: JSON.stringify({ workflow_pending: vnetWorkflowPending }),
    });
    vnetWorkflowPending = null;
    workflowPending = null;
    setVnetTemplateResult(result.reply || result.summary || "Applied.");
    if (result.formatted_tables?.length || result.tool_trace?.length) {
      appendFormattedTables(mergeResultDisplays(result));
    }
  } catch (e) {
    setVnetTemplateResult(e.message, true);
    if (confirmBtn) confirmBtn.disabled = false;
  } finally {
    vnetActionInFlight = false;
  }
}

$("#vnet-template-form")?.addEventListener("change", (ev) => {
  if (ev.target?.name === "namespace") {
    loadVnetDropdownOptions(ev.target.value).then(() => renderVnetTemplateForm()).catch(() => {});
    return;
  }
  if (ev.target?.name === "overlay_protocol") {
    renderVnetTemplateForm();
  }
});
$("#refresh-templates")?.addEventListener("click", () => loadVnetTemplates().catch((e) => setVnetTemplateResult(e.message, true)));
$("#vnet-preview-cr")?.addEventListener("click", () => previewVnetTemplate().catch((e) => setVnetTemplateResult(e.message, true)));
$("#vnet-dry-run")?.addEventListener("click", () => dryRunVnetTemplate().catch((e) => setVnetTemplateResult(e.message, true)));
$("#vnet-confirm-apply")?.addEventListener("click", () => confirmVnetTemplate().catch((e) => setVnetTemplateResult(e.message, true)));


/* === Approved EQL aliases + multi-router compare (EQL tab) === */
let eqlAliasCache = [];
let eqlLastResultRows = [];
let eqlAliasDialogMode = "create";

function eqlRowNode(row) {
  if (!row || typeof row !== "object") return "";
  const asName = (v) => (typeof v === "string" && v.trim() ? v.trim() : "");
  const directKeys = [
    ".namespace.node.name",
    ".node.name",
    "node.name",
    "node-name",
    "node_name",
  ];
  for (const k of directKeys) {
    const hit = asName(row[k]);
    if (hit) return hit;
  }
  if (typeof row.node === "string") {
    const hit = asName(row.node);
    if (hit) return hit;
  } else if (row.node && typeof row.node === "object") {
    const hit = asName(row.node.name) || asName(row.node[".name"]);
    if (hit) return hit;
  }
  for (const [k, v] of Object.entries(row)) {
    if (!/(^|\.)node\.name$/i.test(k)) continue;
    const hit = asName(v);
    if (hit) return hit;
  }
  return "";
}

function eqlDetectPlatform(eqlOrAlias) {
  if (!eqlOrAlias) return "";
  if (typeof eqlOrAlias === "object") {
    const p = String(eqlOrAlias.platform || "").toLowerCase();
    if (p === "srl" || p === "sros") return p;
    return eqlDetectPlatform(eqlOrAlias.eql || "");
  }
  const eql = String(eqlOrAlias);
  if (/\.namespace\.node\.srl\b|\.node\.srl\b|\bnode\.srl\b/i.test(eql)) return "srl";
  if (/\.namespace\.node\.sros\b|\.node\.sros\b|\bnode\.sros\b/i.test(eql)) return "sros";
  return "";
}

function eqlNormalizeOs(os) {
  return String(os || "")
    .toLowerCase()
    .trim()
    .replace(/[_\s]+/g, ".")
    .replace(/\.+/g, ".");
}

function eqlOsMatchesPlatform(os, platform) {
  const p = String(platform || "").toLowerCase().trim();
  if (!p || p === "any" || p === "normal" || p === "all") return false;
  const o = eqlNormalizeOs(os);
  if (!o) return false;
  if (p === "srl") {
    // Accept: srl, nokia_srl, srl.nokia.nx, srlinux, SR Linux, etc.
    return (
      o === "srl" ||
      o.startsWith("srl.") ||
      o.includes("nokia.srl") ||
      o.includes("srl.nokia") ||
      /(?:^|\.)srl(?:\.|$)/.test(o) ||
      o.includes("srlinux") ||
      /sr\.?linux/.test(o)
    );
  }
  if (p === "sros") {
    return (
      o === "sros" ||
      o.startsWith("sros.") ||
      o.includes("nokia.sros") ||
      o.includes("sros.nokia") ||
      /(?:^|\.)sros(?:\.|$)/.test(o) ||
      /sr\.?os/.test(o)
    );
  }
  return o.includes(p);
}

/** Union of platform-applicable + last-result nodes (for bulk checks). */
function eqlHighlightNodeSet() {
  const out = new Set(eqlResultNodeSet);
  for (const n of eqlPlatformNodeSet) out.add(n);
  return out;
}

/** CSS classes: platform-match = OS-applicable; from-result = present in last EQL rows. */
function eqlCompareHighlightClasses(nodeName) {
  const classes = [];
  if (eqlPlatformNodeSet.has(nodeName)) classes.push("platform-match");
  if (eqlResultNodeSet.has(nodeName)) classes.push("from-result");
  return classes.join(" ");
}

function syncComparePlatformHighlights(platformHint) {
  const platform = eqlDetectPlatform(platformHint) || eqlDetectPlatform(eqlCompareContextAlias);
  eqlPlatformNodeSet = new Set();
  if (!platform) return;
  for (const n of eqlManagedNodes) {
    if (!n?.name) continue;
    const os = n.os || n.operatingSystem || n.platform || "";
    if (eqlOsMatchesPlatform(os, platform)) eqlPlatformNodeSet.add(n.name);
  }
}

function eqlGuessCompareKey(rows) {
  if (!rows?.length) return "ipv4-prefix";
  const keys = eqlCollectRowFields(rows);
  const preferred = [
    "ipv4-prefix",
    "ip-prefix",
    ".namespace.node.sros.state.service.vprn.route-table.unicast.ipv4.route.ipv4-prefix",
    ".namespace.node.sros.state.router.ldp.bindings.active.prefixes.ip-prefix",
    "prefix",
    // EVPN RIB rows have no *-prefix column; identity is the MAC/IP pair.
    "mac-address",
    "ip-address",
    "interfacename",
    "name",
  ];
  for (const k of preferred) if (keys.includes(k)) return k;
  // Otherwise pick the most distinguishing identifier-like column. Booleans and
  // scope columns are poor keys (e.g. `backup-route` is true/false everywhere).
  const skip = /^\.namespace\.(name|node\.name)$/;
  let best = "";
  let bestScore = -1;
  for (const k of keys) {
    if (skip.test(k)) continue;
    const values = new Set();
    let usable = true;
    for (const row of rows) {
      const v = row?.[k];
      if (v === undefined || v === null || v === "") continue;
      if (typeof v === "boolean" || typeof v === "object") {
        usable = false;
        break;
      }
      values.add(String(v));
    }
    if (!usable || values.size < 2) continue;
    const score = values.size / rows.length + (/prefix|address|fec|id$/i.test(k) ? 0.5 : 0);
    if (score > bestScore) {
      best = k;
      bestScore = score;
    }
  }
  return best || keys.find((k) => !skip.test(k)) || "ipv4-prefix";
}

function extractEqlRows(result) {
  if (!result) return [];
  if (Array.isArray(result)) return result;
  const sc = result.structuredContent;
  if (sc && Array.isArray(sc.data)) return sc.data;
  if (sc && Array.isArray(sc.rows)) return sc.rows;
  if (Array.isArray(result.data)) return result.data;
  if (Array.isArray(result.rows)) return result.rows;
  if (Array.isArray(result.result)) return result.result;
  const nested = result.result;
  if (nested && Array.isArray(nested.structuredContent?.data)) return nested.structuredContent.data;
  if (nested && Array.isArray(nested.data)) return nested.data;
  if (nested && Array.isArray(nested.rows)) return nested.rows;
  return [];
}

async function loadEqlAliases() {
  const platform = $("#eql-alias-platform")?.value || "all";
  const showDisabled = $("#eql-alias-show-disabled")?.checked;
  const qs = new URLSearchParams();
  if (platform && platform !== "all") qs.set("platform", platform);
  if (!showDisabled) qs.set("enabled_only", "true");
  const body = await api(`/api/eql/aliases?${qs.toString()}`);
  eqlAliasCache = body.aliases || [];
  renderEqlAliases();
}

function renderEqlAliases() {
  const box = $("#eql-alias-groups");
  if (!box) return;
  box.innerHTML = "";
  const showDisabled = $("#eql-alias-show-disabled")?.checked;
  const platformFilter = $("#eql-alias-platform")?.value || "all";
  const categoryFilter = $("#eql-alias-category")?.value || "all";
  const platformOrder = ["normal", "srl", "sros", "any"];
  const categoryOrder = ["routes", "evpn", "ldp", "mpls", "tunnels", "vpn", "alarms", "wan", "fabric", "ops", "general"];
  const platLabels = { normal: "Normal", srl: "SRL (SR Linux)", sros: "SROS (SR OS)", any: "Any" };

  const byPlat = {};
  for (const a of eqlAliasCache) {
    if (!showDisabled && a.enabled === false) continue;
    if (platformFilter !== "all" && a.platform !== platformFilter && a.platform !== "any") continue;
    const cat = (a.category || "general").toLowerCase();
    if (categoryFilter !== "all" && cat !== categoryFilter) continue;
    const p = platformOrder.includes(a.platform) ? a.platform : "any";
    if (!byPlat[p]) byPlat[p] = {};
    if (!byPlat[p][cat]) byPlat[p][cat] = [];
    byPlat[p][cat].push(a);
  }

  let any = false;
  for (const p of platformOrder) {
    const cats = byPlat[p];
    if (!cats || !Object.keys(cats).length) continue;
    any = true;
    const block = document.createElement("div");
    block.className = "eql-alias-platform-block";
    const pTitle = document.createElement("div");
    pTitle.className = "eql-alias-platform-title";
    pTitle.textContent = platLabels[p] || p;
    block.appendChild(pTitle);

    const catKeys = [
      ...categoryOrder.filter((c) => cats[c]?.length),
      ...Object.keys(cats).filter((c) => !categoryOrder.includes(c)).sort(),
    ];
    for (const cat of catKeys) {
      const list = cats[cat] || [];
      if (!list.length) continue;
      const catBlock = document.createElement("div");
      catBlock.className = "eql-alias-cat-block";
      const cTitle = document.createElement("div");
      cTitle.className = "eql-alias-cat-title";
      cTitle.textContent = cat;
      catBlock.appendChild(cTitle);
      const chips = document.createElement("div");
      chips.className = "eql-alias-chips";
      for (const a of list) {
        const chip = document.createElement("div");
        chip.className = "eql-alias-chip" + (a.enabled === false ? " disabled" : "");
        chip.title = `${a.title || a.alias}\n${a.eql}`;
        const run = document.createElement("button");
        run.type = "button";
        run.className = "alias-run";
        run.textContent = a.alias;
        run.onclick = () => applyEqlAlias(a, false);
        run.ondblclick = () => applyEqlAlias(a, true);
        chip.appendChild(run);
        if (a.counter_only || /counter-only/i.test(a.description || "")) {
          const b = document.createElement("span");
          b.className = "eql-alias-badge counter";
          b.textContent = "counter";
          chip.appendChild(b);
        }
        if (a.note_only || /^NOTE:/i.test(a.description || "")) {
          const b = document.createElement("span");
          b.className = "eql-alias-badge note";
          b.textContent = "note";
          chip.appendChild(b);
        }
        if (a.cli_only) {
          const b = document.createElement("span");
          b.className = "eql-alias-badge cli";
          b.textContent = "CLI";
          chip.appendChild(b);
        }
        const edit = document.createElement("button");
        edit.type = "button";
        edit.className = "alias-edit";
        edit.textContent = "✎";
        edit.title = "Edit";
        edit.onclick = (e) => { e.stopPropagation(); openEqlAliasDialog(a); };
        const dis = document.createElement("button");
        dis.type = "button";
        dis.className = "alias-disable";
        dis.textContent = a.enabled === false ? "Enable" : "Disable";
        dis.title = a.enabled === false ? "Enable alias" : "Disable alias (preferred over delete)";
        dis.onclick = (e) => { e.stopPropagation(); toggleEqlAliasEnabled(a); };
        const del = document.createElement("button");
        del.type = "button";
        del.className = "alias-del";
        del.textContent = "✕";
        del.title = "Move to trash";
        del.onclick = (e) => { e.stopPropagation(); deleteEqlAlias(a); };
        chip.appendChild(edit);
        chip.appendChild(dis);
        chip.appendChild(del);
        chips.appendChild(chip);
      }
      catBlock.appendChild(chips);
      block.appendChild(catBlock);
    }
    box.appendChild(block);
  }
  if (!any) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = "No aliases for this filter.";
    box.appendChild(empty);
  }
}

async function applyEqlAlias(alias, runNow) {
  const input = $("#eql-tab-input");
  if (!input || !alias?.eql) return;
  input.value = alias.eql;
  input.focus();
  hideEqlSuggest();
  showOutput({ alias: alias.alias, eql: alias.eql, platform: alias.platform, category: alias.category });
  eqlCompareContextAlias = alias;
  // Ensure TopoNode inventory is loaded so SRL/SROS platform highlighting covers all capable nodes,
  // not only nodes that happen to appear in a later result set.
  if (!eqlManagedNodes.length) {
    try {
      await loadManagedCompareNodes();
    } catch (e) {
      showOutput(e.message || String(e), true);
    }
  } else {
    syncComparePlatformHighlights(alias);
    renderCompareNodePicker();
  }
  // Gate node selection from the saved entry's `platform` before any run.
  await refreshComparePlatformGating(alias.eql, alias.platform || "").catch(() => {});
  if (runNow) runEqlTabQuery(alias.eql).catch((e) => showOutput(e.message, true));
}

function openEqlAliasDialog(existing = null) {
  const dlg = $("#eql-alias-dialog");
  if (!dlg) return;
  eqlAliasDialogMode = existing?.id ? "edit" : "create";
  $("#eql-alias-dialog-title").textContent = existing?.id ? "Edit alias" : "Add alias";
  $("#eql-alias-edit-id").value = existing?.id || "";
  $("#eql-alias-field-alias").value = existing?.alias || "";
  $("#eql-alias-field-title").value = existing?.title || "";
  $("#eql-alias-field-platform").value = existing?.platform || "sros";
  $("#eql-alias-field-category").value = existing?.category || "general";
  $("#eql-alias-field-description").value = existing?.description || "";
  $("#eql-alias-field-eql").value = existing?.eql || ($("#eql-tab-input")?.value || "");
  $("#eql-alias-field-enabled").checked = existing?.enabled !== false;
  if (typeof dlg.showModal === "function") dlg.showModal();
  else dlg.setAttribute("open", "true");
}

async function saveEqlAliasFromForm(ev) {
  if (ev) ev.preventDefault();
  const dlg = $("#eql-alias-dialog");
  const submitter = ev?.submitter;
  if (submitter?.value === "cancel") {
    dlg?.close?.();
    return;
  }
  const body = {
    alias: $("#eql-alias-field-alias")?.value?.trim(),
    title: $("#eql-alias-field-title")?.value?.trim() || undefined,
    platform: $("#eql-alias-field-platform")?.value || "any",
    category: $("#eql-alias-field-category")?.value?.trim() || "general",
    description: $("#eql-alias-field-description")?.value?.trim() || "",
    eql: $("#eql-alias-field-eql")?.value?.trim(),
    enabled: !!$("#eql-alias-field-enabled")?.checked,
  };
  try {
    if (eqlAliasDialogMode === "edit") {
      const id = $("#eql-alias-edit-id")?.value;
      await api(`/api/eql/aliases/${encodeURIComponent(id)}`, { method: "PUT", body: JSON.stringify(body) });
    } else {
      await api("/api/eql/aliases", { method: "POST", body: JSON.stringify(body) });
    }
    dlg?.close?.();
    await loadEqlAliases();
  } catch (e) {
    showOutput(e.message || String(e), true);
  }
}

async function toggleEqlAliasEnabled(alias) {
  if (!alias?.id) return;
  try {
    await api(`/api/eql/aliases/${encodeURIComponent(alias.id)}`, {
      method: "PUT",
      body: JSON.stringify({ enabled: alias.enabled === false }),
    });
    await loadEqlAliases();
  } catch (e) {
    showOutput(e.message || String(e), true);
  }
}

async function deleteEqlAlias(aliasOrId) {
  const alias = typeof aliasOrId === "string" ? { id: aliasOrId, alias: aliasOrId } : aliasOrId;
  if (!alias?.id) return;
  const name = alias.alias || alias.title || alias.id;
  if (!confirm(`Move alias "${name}" to trash?\n\nYou can restore it later from Trash.`)) return;
  if (!confirm(`Confirm trash for "${name}"?\n\nThis removes it from the active list (soft-delete).`)) return;
  try {
    await api(`/api/eql/aliases/${encodeURIComponent(alias.id)}`, { method: "DELETE" });
    await loadEqlAliases();
    if (!$("#eql-alias-trash")?.classList.contains("hidden")) await loadEqlAliasTrash();
  } catch (e) {
    showOutput(e.message || String(e), true);
  }
}

async function loadEqlAliasTrash() {
  const box = $("#eql-alias-trash");
  if (!box) return;
  const body = await api("/api/eql/aliases/trash");
  const items = body.aliases || [];
  box.innerHTML = "";
  const title = document.createElement("div");
  title.className = "eql-alias-trash-title";
  title.textContent = `Trash (${items.length}) — restore or permanently purge`;
  box.appendChild(title);
  if (!items.length) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = "Trash is empty.";
    box.appendChild(empty);
    return;
  }
  for (const a of items) {
    const row = document.createElement("div");
    row.className = "eql-alias-trash-row";
    const label = document.createElement("span");
    label.textContent = `${a.alias} · ${a.platform}/${a.category || "general"}`;
    label.title = a.eql || "";
    const restore = document.createElement("button");
    restore.type = "button";
    restore.className = "btn secondary";
    restore.textContent = "Restore";
    restore.onclick = async () => {
      await api(`/api/eql/aliases/trash/${encodeURIComponent(a.id)}/restore`, { method: "POST", body: "{}" });
      await loadEqlAliases();
      await loadEqlAliasTrash();
    };
    const purge = document.createElement("button");
    purge.type = "button";
    purge.className = "btn secondary";
    purge.textContent = "Purge";
    purge.onclick = async () => {
      if (!confirm(`Permanently delete trashed alias "${a.alias}"?`)) return;
      if (!confirm(`Final confirm: permanently purge "${a.alias}"?`)) return;
      await api(`/api/eql/aliases/trash/${encodeURIComponent(a.id)}`, { method: "DELETE" });
      await loadEqlAliasTrash();
    };
    row.appendChild(label);
    row.appendChild(restore);
    row.appendChild(purge);
    box.appendChild(row);
  }
}

function toggleEqlAliasTrash() {
  const box = $("#eql-alias-trash");
  if (!box) return;
  const hidden = box.classList.toggle("hidden");
  if (!hidden) loadEqlAliasTrash().catch((e) => showOutput(e.message, true));
}

let eqlManagedNodes = [];
let eqlResultNodeSet = new Set();
let eqlPlatformNodeSet = new Set();
let eqlCompareSetA = new Set();
let eqlCompareSetB = new Set();
let eqlCompareContextAlias = null;
/** Server-side platform applicability + equivalents for the current query. */
let eqlPlatformInfo = null;
/** Union of field names across the last result rows (drives the key picker). */
let eqlResultFields = [];
/** Explicit key fields; empty means "auto" (see resolveCompareKeyFields). */
let eqlCompareKeyFields = [];
/** Explicit value fields; empty means "every non-key field". */
let eqlCompareValueFields = [];
/** field -> { uniqueness, fill, sample, scalar } over the last result. */
let eqlCompareFieldStats = new Map();

/** Node-identity columns: they differ between sets by construction, never compare them. */
const COMPARE_NODE_ID_FIELD = /(^|[.\-_])node[.\-_]?name$/i;

function isCompareNodeIdField(field) {
  return field === "node" || COMPARE_NODE_ID_FIELD.test(field);
}

/** Fetch platform applicability for a query; null when unavailable. */
async function loadEqlPlatformInfo(eql, platformHint = "") {
  const text = String(eql || "").trim();
  if (!text) {
    eqlPlatformInfo = null;
    return null;
  }
  const qs = new URLSearchParams({ eql: text });
  if (platformHint) qs.set("platform", platformHint);
  try {
    eqlPlatformInfo = await api(`/api/eql/platform-info?${qs.toString()}`);
  } catch {
    // Fall back to client-side sniffing so gating degrades instead of breaking.
    const detected = eqlDetectPlatform(text) || "any";
    eqlPlatformInfo = {
      platform: detected,
      allowed_os: detected === "srl" || detected === "sros" ? [detected] : ["srl", "sros"],
      reason: "",
      equivalents: [],
    };
  }
  return eqlPlatformInfo;
}

/** Operating systems that can satisfy the current query. */
function eqlAllowedOsList() {
  const allowed = eqlPlatformInfo?.allowed_os;
  if (Array.isArray(allowed) && allowed.length) return allowed;
  return ["srl", "sros"];
}

/**
 * Why a node cannot be used with the current query ("" = usable).
 * Nodes with an unknown OS are never blocked — we do not guess.
 */
function eqlNodeBlockedReason(node) {
  const platform = String(eqlPlatformInfo?.platform || "").toLowerCase();
  if (platform !== "srl" && platform !== "sros") return "";
  const os = node?.os || node?.operatingSystem || node?.platform || "";
  if (!os) return "";
  if (eqlOsMatchesPlatform(os, platform)) return "";
  const wanted = platform === "srl" ? "SR Linux" : "SR OS";
  const actual = eqlOsMatchesPlatform(os, "srl") ? "SRL" : eqlOsMatchesPlatform(os, "sros") ? "SROS" : os;
  return `${wanted}-only query — ${node.name} runs ${actual}`;
}

function eqlNodeIsBlocked(nodeName) {
  const node = eqlManagedNodes.find((n) => n?.name === nodeName);
  if (!node) return false;
  return !!eqlNodeBlockedReason(node);
}

/** Drop nodes from Set A/B that the current query can no longer satisfy. */
function pruneBlockedCompareSelections() {
  const dropped = [];
  for (const set of [eqlCompareSetA, eqlCompareSetB]) {
    for (const name of [...set]) {
      if (eqlNodeIsBlocked(name)) {
        set.delete(name);
        dropped.push(name);
      }
    }
  }
  return dropped;
}

async function refreshComparePlatformGating(eql, platformHint = "") {
  await loadEqlPlatformInfo(eql, platformHint);
  const dropped = pruneBlockedCompareSelections();
  syncComparePlatformHighlights(eqlCompareContextAlias || eql);
  renderCompareNodePicker();
  renderComparePlatformNotice(dropped);
  // Aliases and equivalent-swaps set the query programmatically, so the
  // "this path polls" hint has to refresh here rather than on an input event.
  renderEqlTransportNote();
}

function populateCompareNodesFromRows(rows, eqlQuery = "") {
  eqlResultNodeSet = new Set(
    (rows || []).map(eqlRowNode).filter((n) => typeof n === "string" && n)
  );
  eqlResultFields = eqlCollectRowFields(rows);
  eqlCompareFieldStats = eqlComputeCompareFieldStats(rows);
  pruneCompareFieldSelections();
  if (eqlQuery) {
    const detected = eqlDetectPlatform(eqlQuery);
    if (detected) {
      eqlCompareContextAlias = {
        ...(eqlCompareContextAlias || {}),
        platform: detected,
        eql: eqlQuery,
      };
    }
  }
  syncComparePlatformHighlights(eqlCompareContextAlias || eqlQuery);
  renderCompareNodePicker();
  renderCompareKeyFieldPickers();
  refreshComparePlatformGating(
    eqlQuery || eqlCompareContextAlias?.eql || "",
    eqlCompareContextAlias?.platform || ""
  ).catch(() => {});
}

async function loadManagedCompareNodes() {
  const ns = $("#eql-tab-namespace")?.value || "";
  const qs = new URLSearchParams();
  if (ns) qs.set("namespace", ns);
  try {
    const body = await api(`/api/eql/nodes?${qs.toString()}`);
    eqlManagedNodes = body.nodes || [];
  } catch (e) {
    eqlManagedNodes = [...eqlResultNodeSet].map((name) => ({ name, os: "", state: "" }));
    showOutput(`TopoNode inventory unavailable (${e.message}); using last-result nodes only.`, true);
  }
  syncComparePlatformHighlights(eqlCompareContextAlias);
  // OS data only arrives with the inventory, so re-apply gating once we have it.
  const dropped = pruneBlockedCompareSelections();
  renderCompareNodePicker();
  renderComparePlatformNotice(dropped);
}

/** Union of keys across result rows, preferring keys that appear most often. */
function eqlCollectRowFields(rows) {
  const counts = new Map();
  for (const row of rows || []) {
    if (!row || typeof row !== "object") continue;
    for (const key of Object.keys(row)) {
      counts.set(key, (counts.get(key) || 0) + 1);
    }
  }
  return [...counts.keys()].sort((a, b) => {
    const diff = (counts.get(b) || 0) - (counts.get(a) || 0);
    return diff !== 0 ? diff : a.localeCompare(b);
  });
}

/**
 * Per-field stats used to rank the key picker. Uniqueness is measured *within a
 * node* — a diff key has to identify a row on one node, and a column like
 * `interface` repeats across nodes while still being a perfect key.
 */
function eqlComputeCompareFieldStats(rows) {
  const stats = new Map();
  const byNode = new Map();
  for (const row of rows || []) {
    if (!row || typeof row !== "object") continue;
    const node = eqlRowNode(row) || "";
    if (!byNode.has(node)) byNode.set(node, []);
    byNode.get(node).push(row);
  }
  const total = (rows || []).length;
  for (const field of eqlResultFields) {
    let filled = 0;
    let scalar = true;
    let sample = "";
    const ratios = [];
    for (const nodeRows of byNode.values()) {
      const values = new Set();
      let counted = 0;
      for (const row of nodeRows) {
        const v = row?.[field];
        if (v === undefined || v === null || v === "") continue;
        if (typeof v === "object") {
          scalar = false;
          continue;
        }
        filled += 1;
        counted += 1;
        values.add(String(v));
        if (!sample) sample = String(v);
      }
      if (counted) ratios.push(values.size / counted);
    }
    const uniqueness = ratios.length ? ratios.reduce((a, b) => a + b, 0) / ratios.length : 0;
    stats.set(field, {
      uniqueness,
      fill: total ? filled / total : 0,
      sample,
      scalar,
    });
  }
  return stats;
}

const COMPARE_KEY_NAME_HINT =
  /(^|[.\-_])(name|prefix|address|mac|interface|id|index|peer|neighbor|neighbour|vlan|vni|evi|fec|route)([.\-_]|$)/i;

/** Higher is a better row identity. Negative means "unusable as a key". */
function eqlCompareFieldKeyScore(field) {
  const st = eqlCompareFieldStats.get(field);
  if (!st || !st.scalar) return -1;
  if (isCompareNodeIdField(field)) return -1;
  return st.uniqueness + st.fill * 0.3 + (COMPARE_KEY_NAME_HINT.test(field) ? 0.4 : 0);
}

/** Result fields ordered by key suitability, best first. */
function eqlCompareOrderedFields() {
  return [...eqlResultFields].sort((a, b) => {
    const diff = eqlCompareFieldKeyScore(b) - eqlCompareFieldKeyScore(a);
    return diff !== 0 ? diff : a.localeCompare(b);
  });
}

function pruneCompareFieldSelections() {
  const available = new Set(eqlResultFields);
  eqlCompareKeyFields = eqlCompareKeyFields.filter((f) => available.has(f));
  eqlCompareValueFields = eqlCompareValueFields.filter((f) => available.has(f));
}

/**
 * Non-blocking notice: platform scope of the query, plus one-click equivalents
 * from the maintained coverage matrix (normalized preferred when it covers both).
 */
function renderComparePlatformNotice(droppedNodes = []) {
  const box = $("#eql-compare-notice");
  if (!box) return;
  const info = eqlPlatformInfo;
  box.innerHTML = "";
  const platform = String(info?.platform || "").toLowerCase();
  const equivalents = info?.equivalents || [];
  const blockedPresent = eqlManagedNodes.some((n) => !!eqlNodeBlockedReason(n));
  const interesting =
    (platform === "srl" || platform === "sros") && (blockedPresent || equivalents.length);
  if (!info || (!interesting && !info.advisory && !droppedNodes.length)) {
    box.classList.add("hidden");
    return;
  }
  box.classList.remove("hidden");

  const head = document.createElement("div");
  head.className = "eql-compare-notice-head";
  const parts = [];
  if (info.reason) parts.push(info.reason);
  if (info.function) parts.push(`Function: ${info.function}.`);
  if (info.advisory) parts.push(info.advisory);
  if (droppedNodes.length) {
    parts.push(`Removed from the compare sets: ${droppedNodes.join(", ")}.`);
  }
  head.textContent = parts.join(" ");
  box.appendChild(head);

  if (equivalents.length) {
    const actions = document.createElement("div");
    actions.className = "eql-compare-notice-actions";
    for (const eq of equivalents) {
      if (!eq.eql) {
        const span = document.createElement("span");
        span.className = "eql-compare-notice-cli";
        span.textContent = eq.label;
        span.title = eq.note || "";
        actions.appendChild(span);
        continue;
      }
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className =
        "btn secondary eql-compare-equiv" +
        (eq.kind === "normalized" ? " eql-compare-equiv--normal" : "") +
        (eq.known_empty ? " eql-compare-equiv--empty" : "");
      btn.textContent = eq.label;
      btn.title = `${eq.eql}${eq.note ? "\n\n" + eq.note : ""}`;
      btn.onclick = () => applyEqlEquivalent(eq);
      actions.appendChild(btn);
    }
    box.appendChild(actions);
  }
}

/** Swap the EQL tab query to an equivalent and re-gate the node picker. */
function applyEqlEquivalent(eq) {
  const input = $("#eql-tab-input");
  if (!input || !eq?.eql) return;
  input.value = eq.eql;
  input.focus();
  eqlCompareContextAlias = { platform: eq.platform || "", eql: eq.eql };
  refreshComparePlatformGating(eq.eql, eq.platform || "").catch(() => {});
  showOutput(
    `Query swapped to the ${eq.platform === "normal" ? "normalized" : String(eq.platform || "").toUpperCase()} ` +
      `equivalent — run it to refresh results.\n${eq.eql}`
  );
}

/**
 * What the next diff would actually use, including the auto fallbacks, so the
 * picker always previews the real behaviour instead of an empty selection.
 */
function compareRolePreview() {
  const autoKey = !eqlCompareKeyFields.length;
  const keys = resolveCompareKeyFields(eqlLastResultRows);
  const autoValues = !eqlCompareValueFields.length;
  const values = resolveCompareValueFields(keys);
  return { keys, values: new Set(values), keySet: new Set(keys), autoKey, autoValues };
}

/** Turn the auto fallbacks into explicit lists so later clicks are WYSIWYG. */
function materializeCompareRoles() {
  const preview = compareRolePreview();
  eqlCompareKeyFields = preview.keys.filter((f) => eqlResultFields.includes(f));
  eqlCompareValueFields = [...preview.values];
}

function setCompareFieldRole(field, role) {
  materializeCompareRoles();
  eqlCompareKeyFields = eqlCompareKeyFields.filter((f) => f !== field);
  eqlCompareValueFields = eqlCompareValueFields.filter((f) => f !== field);
  if (role === "key") eqlCompareKeyFields.push(field);
  else if (role === "value") eqlCompareValueFields.push(field);
  renderCompareKeyFieldPickers();
}

function resetCompareFieldRoles() {
  eqlCompareKeyFields = [];
  eqlCompareValueFields = [];
  const search = $("#eql-compare-field-search");
  if (search) search.value = "";
  renderCompareKeyFieldPickers();
}

/** Toolbar label — the key is the one thing worth seeing without opening the panel. */
function updateCompareKeySummary() {
  const label = $("#eql-compare-key-summary");
  if (!label) return;
  const { keys, autoKey } = compareRolePreview();
  const text = keys.length ? keys.join(" + ") : "auto";
  label.textContent = autoKey && keys.length ? `${text} (auto)` : text;
  label.title = keys.length
    ? `Rows are matched on ${keys.join(" + ")}${autoKey ? " (chosen automatically)" : ""}`
    : "Run a query, then pick the field that identifies a row";
}

const COMPARE_ROLES = [
  { id: "off", label: "—", hint: "Ignore this field" },
  { id: "key", label: "Key", hint: "Use as row identity" },
  { id: "value", label: "Value", hint: "Compare where keys match" },
];

function renderCompareKeyFieldPickers() {
  updateCompareKeySummary();
  const box = $("#eql-compare-field-roles");
  const state = $("#eql-compare-keys-state");
  if (!box) return;
  box.innerHTML = "";
  if (!eqlResultFields.length) {
    const empty = document.createElement("p");
    empty.className = "eql-compare-empty";
    empty.textContent = "Run a query to list its fields.";
    box.appendChild(empty);
    if (state) state.textContent = "";
    return;
  }

  const { keySet, values, autoKey, autoValues } = compareRolePreview();
  if (state) {
    state.textContent =
      `${keySet.size} key field${keySet.size === 1 ? "" : "s"}${autoKey ? " (auto)" : ""}` +
      ` · ${values.size} compared${autoValues ? " (all non-key)" : ""}`;
  }

  const filter = ($("#eql-compare-field-search")?.value || "").trim().toLowerCase();
  const fields = eqlCompareOrderedFields().filter((f) => !filter || f.toLowerCase().includes(filter));
  if (!fields.length) {
    const empty = document.createElement("p");
    empty.className = "eql-compare-empty";
    empty.textContent = "No field matches that filter.";
    box.appendChild(empty);
    return;
  }

  for (const field of fields) {
    const role = keySet.has(field) ? "key" : values.has(field) ? "value" : "off";
    const auto = (role === "key" && autoKey) || (role === "value" && autoValues);
    const st = eqlCompareFieldStats.get(field);

    const row = document.createElement("div");
    row.className = `eql-compare-role-row role-${role}${auto ? " is-auto" : ""}`;

    const name = document.createElement("span");
    name.className = "eql-compare-role-name";
    name.textContent = field;
    name.title = field;
    row.appendChild(name);

    const tags = document.createElement("span");
    tags.className = "eql-compare-role-tags";
    if (st && st.scalar && st.uniqueness >= 0.995 && !isCompareNodeIdField(field)) {
      const tag = document.createElement("span");
      tag.className = "eql-compare-tag good";
      tag.textContent = "unique";
      tag.title = "Never repeats within a node — a strong key";
      tags.appendChild(tag);
    } else if (st && st.scalar && st.uniqueness > 0 && st.uniqueness < 0.2) {
      const tag = document.createElement("span");
      tag.className = "eql-compare-tag weak";
      tag.textContent = "repeats";
      tag.title = "Repeats heavily within a node — a poor key";
      tags.appendChild(tag);
    }
    if (isCompareNodeIdField(field)) {
      const tag = document.createElement("span");
      tag.className = "eql-compare-tag weak";
      tag.textContent = "node id";
      tag.title = "Identifies the node itself, so it always differs between sets";
      tags.appendChild(tag);
    }
    row.appendChild(tags);

    const sample = document.createElement("span");
    sample.className = "eql-compare-role-sample";
    sample.textContent = st?.sample ? st.sample : "";
    sample.title = st?.sample || "";
    row.appendChild(sample);

    const toggle = document.createElement("div");
    toggle.className = "eql-compare-role-toggle";
    toggle.setAttribute("role", "group");
    toggle.setAttribute("aria-label", `Role for ${field}`);
    for (const opt of COMPARE_ROLES) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `eql-compare-role-btn${role === opt.id ? " active" : ""}`;
      btn.textContent = opt.label;
      btn.title = opt.hint;
      btn.setAttribute("aria-pressed", role === opt.id ? "true" : "false");
      btn.onclick = () => setCompareFieldRole(field, opt.id);
      toggle.appendChild(btn);
    }
    row.appendChild(toggle);
    box.appendChild(row);
  }
}

function eqlCompareCandidateList() {
  const filter = ($("#eql-compare-filter")?.value || "").trim().toLowerCase();
  const fromResultOnly = !!$("#eql-compare-from-result")?.checked;
  const names = new Map();
  for (const n of eqlManagedNodes) {
    if (!n?.name) continue;
    names.set(n.name, n);
  }
  for (const n of eqlResultNodeSet) {
    if (!names.has(n)) names.set(n, { name: n, os: "", state: "", fromResult: true });
  }
  let list = [...names.values()].sort((a, b) => a.name.localeCompare(b.name));
  if (fromResultOnly) {
    list = list.filter((n) => eqlResultNodeSet.has(n.name));
  }
  if (filter) {
    list = list.filter(
      (n) => n.name.toLowerCase().includes(filter) || String(n.os || "").toLowerCase().includes(filter)
    );
  }
  return list;
}

function addToCompareSet(setName, nodeName) {
  if (!nodeName) return;
  const node = eqlManagedNodes.find((n) => n?.name === nodeName);
  const blocked = node ? eqlNodeBlockedReason(node) : "";
  if (blocked) {
    showOutput(`${blocked} — not added to Set ${setName.toUpperCase()}.`, true);
    return;
  }
  if (setName === "a") {
    eqlCompareSetA.add(nodeName);
    eqlCompareSetB.delete(nodeName);
  } else {
    eqlCompareSetB.add(nodeName);
    eqlCompareSetA.delete(nodeName);
  }
  renderCompareNodePicker();
}

function removeFromCompareSet(setName, nodeName) {
  if (setName === "a") eqlCompareSetA.delete(nodeName);
  else eqlCompareSetB.delete(nodeName);
  renderCompareNodePicker();
}

function renderCompareSetChips(boxId, setObj, setName) {
  const box = $(boxId);
  if (!box) return;
  box.innerHTML = "";
  const items = [...setObj].sort();
  if (!items.length) {
    const empty = document.createElement("p");
    empty.className = "eql-compare-empty";
    empty.textContent = setName === "a" ? "Add baseline node(s)" : "Add peer node(s)";
    box.appendChild(empty);
    return;
  }
  for (const name of items) {
    const chip = document.createElement("div");
    const chipHl = eqlCompareHighlightClasses(name);
    chip.className = "eql-compare-chip" + (chipHl ? " " + chipHl : "");
    const label = document.createElement("span");
    label.className = "chip-name";
    label.textContent = name;
    label.title = name;
    const rm = document.createElement("button");
    rm.type = "button";
    rm.className = "chip-rm";
    rm.textContent = "×";
    rm.title = "Remove";
    rm.onclick = () => removeFromCompareSet(setName, name);
    chip.appendChild(label);
    chip.appendChild(rm);
    box.appendChild(chip);
  }
}

function renderCompareNodePicker() {
  const box = $("#eql-compare-candidates");
  if (!box) return;
  const list = eqlCompareCandidateList();
  box.innerHTML = "";
  if (!list.length) {
    const empty = document.createElement("p");
    empty.className = "eql-compare-empty";
    empty.textContent = eqlResultNodeSet.size && $("#eql-compare-from-result")?.checked
      ? "No last-result nodes match this search."
      : "No managed nodes yet — click ↻ nodes or run an EQL query.";
    box.appendChild(empty);
  } else {
    for (const n of list) {
      const row = document.createElement("div");
      const rowHl = eqlCompareHighlightClasses(n.name);
      const blocked = eqlNodeBlockedReason(n);
      row.className =
        "eql-compare-cand" + (rowHl ? " " + rowHl : "") + (blocked ? " blocked" : "");
      if (blocked) {
        row.title = blocked;
        row.setAttribute("aria-disabled", "true");
      } else if (rowHl) {
        row.title = (eqlPlatformNodeSet.has(n.name) ? "Platform-applicable" : "")
          + (eqlPlatformNodeSet.has(n.name) && eqlResultNodeSet.has(n.name) ? " · " : "")
          + (eqlResultNodeSet.has(n.name) ? "In last result" : "");
      }
      const name = document.createElement("span");
      name.className = "cand-name";
      name.textContent = n.name;
      name.title = blocked || n.name;
      row.appendChild(name);
      if (n.os) {
        const os = document.createElement("span");
        os.className = "node-os";
        os.textContent = n.os;
        row.appendChild(os);
      }
      const inA = eqlCompareSetA.has(n.name);
      const inB = eqlCompareSetB.has(n.name);
      const btnA = document.createElement("button");
      btnA.type = "button";
      btnA.className = "cand-add";
      btnA.textContent = "A";
      btnA.title = blocked || "Add to Set A (baseline)";
      btnA.disabled = inA || !!blocked;
      btnA.onclick = () => addToCompareSet("a", n.name);
      const btnB = document.createElement("button");
      btnB.type = "button";
      btnB.className = "cand-add";
      btnB.textContent = "B";
      btnB.title = blocked || "Add to Set B (peers)";
      btnB.disabled = inB || !!blocked;
      btnB.onclick = () => addToCompareSet("b", n.name);
      row.appendChild(btnA);
      row.appendChild(btnB);
      if (blocked) {
        const why = document.createElement("span");
        why.className = "cand-blocked-why";
        why.textContent = "not applicable";
        why.title = blocked;
        row.appendChild(why);
      }
      box.appendChild(row);
    }
  }
  renderCompareSetChips("#eql-compare-set-a", eqlCompareSetA, "a");
  renderCompareSetChips("#eql-compare-set-b", eqlCompareSetB, "b");
}

/** Identity key field list for the diff (composite keys supported). */
function resolveCompareKeyFields(rows) {
  if (eqlCompareKeyFields.length) return [...eqlCompareKeyFields];
  const guess = eqlGuessCompareKey(rows);
  return guess ? [guess] : [];
}

/**
 * Fields compared once rows match on the key. An empty selection means "every
 * non-key field", minus node-identity columns which differ between sets by
 * construction and would otherwise mark every row as changed.
 */
function resolveCompareValueFields(keyFields) {
  const keys = new Set(keyFields);
  if (eqlCompareValueFields.length) {
    return eqlCompareValueFields.filter((f) => !keys.has(f));
  }
  return eqlResultFields.filter((f) => !keys.has(f) && !isCompareNodeIdField(f));
}

const COMPARE_KEY_SEP = "\u0001";

/** Composite key for a row; null when every key component is empty. */
function compositeKeyOf(row, fields) {
  const parts = fields.map((f) => row?.[f]);
  if (parts.every((v) => v === undefined || v === null || v === "")) return null;
  return parts
    .map((v) => (v === undefined || v === null ? "" : String(v)))
    .join(COMPARE_KEY_SEP);
}

/** Readable composite key: "field=value · field=value" (bare value if single). */
function formatCompositeKey(key, fields) {
  const parts = String(key).split(COMPARE_KEY_SEP);
  if (fields.length <= 1) return parts[0] ?? "";
  return fields.map((f, i) => `${f}=${parts[i] ?? ""}`).join(" · ");
}

function toggleCompareKeysPanel() {
  const panel = $("#eql-compare-keys-panel");
  if (!panel) return;
  const hidden = panel.classList.toggle("hidden");
  $("#eql-compare-keys-toggle")?.setAttribute("aria-expanded", hidden ? "false" : "true");
  if (!hidden) {
    renderCompareKeyFieldPickers();
    $("#eql-compare-field-search")?.focus();
  }
}

/** True once a diff has actually rendered, so live ticks know there is one to refresh. */
let eqlCompareHasRun = false;
let eqlCompareLiveAt = 0;

/**
 * Keep a rendered diff in step with the live feed. Live can tick sub-second, so
 * the re-diff is throttled — the point is a diff that tracks reality, not one that
 * repaints faster than it can be read.
 */
function maybeRefreshCompareFromLive() {
  if (!eqlLiveActive || !eqlCompareHasRun) return;
  if (!$("#eql-compare-follow-live")?.checked) return;
  const now = Date.now();
  if (now - eqlCompareLiveAt < 1000) return;
  eqlCompareLiveAt = now;
  runEqlCompare({ live: true });
}

function clearCompareSets() {
  eqlCompareSetA = new Set();
  eqlCompareSetB = new Set();
  renderCompareNodePicker();
}

function runEqlCompare({ live = false } = {}) {
  const rows = eqlLastResultRows;
  const panel = $("#eql-compare-results");
  if (!panel) return;
  const prevScroll = live ? panel.scrollTop : 0;
  if (!rows.length) {
    panel.classList.remove("hidden");
    panel.innerHTML = `<div class="eql-compare-summary">No EQL result yet — run a query / alias first.</div>`;
    return;
  }
  const sideA = [...eqlCompareSetA];
  const sideB = [...eqlCompareSetB];
  if (!sideA.length || !sideB.length) {
    panel.classList.remove("hidden");
    panel.innerHTML = `<div class="eql-compare-summary">Add at least one node to Set A and one to Set B.</div>`;
    return;
  }
  eqlCompareHasRun = true;
  const keyFields = resolveCompareKeyFields(rows);
  if (!eqlResultFields.length) eqlResultFields = eqlCollectRowFields(rows);
  const valueFields = resolveCompareValueFields(keyFields);
  // key -> Map(valueField -> Set of values) per side.
  const collect = (names) => {
    const out = new Map();
    for (const row of rows) {
      const n = eqlRowNode(row);
      if (!names.includes(n)) continue;
      const key = compositeKeyOf(row, keyFields);
      if (key === null) continue;
      let vals = out.get(key);
      if (!vals) {
        vals = new Map();
        out.set(key, vals);
      }
      for (const f of valueFields) {
        const v = row?.[f];
        if (!vals.has(f)) vals.set(f, new Set());
        vals.get(f).add(v === undefined || v === null ? "" : String(v));
      }
    }
    return out;
  };
  const mapA = collect(sideA);
  const mapB = collect(sideB);
  const onlyA = [...mapA.keys()].filter((k) => !mapB.has(k)).sort();
  const onlyB = [...mapB.keys()].filter((k) => !mapA.has(k)).sort();
  const both = [...mapA.keys()].filter((k) => mapB.has(k)).sort();

  // Split "both" into unchanged vs changed when value fields are selected.
  const changed = [];
  const unchanged = [];
  const setToText = (s) => [...(s || [])].sort().join(" | ");
  for (const key of both) {
    if (!valueFields.length) {
      unchanged.push(key);
      continue;
    }
    const diffs = [];
    for (const f of valueFields) {
      const av = setToText(mapA.get(key)?.get(f));
      const bv = setToText(mapB.get(key)?.get(f));
      if (av !== bv) diffs.push({ field: f, a: av, b: bv });
    }
    if (diffs.length) changed.push({ key, diffs });
    else unchanged.push(key);
  }

  panel.classList.remove("hidden");
  panel.innerHTML = "";
  const summary = document.createElement("div");
  summary.className = "eql-compare-summary";
  const ctx = eqlCompareContextAlias?.alias ? ` · alias=${eqlCompareContextAlias.alias}` : "";
  const aLabel = sideA.join(", ");
  const bLabel = sideB.join(", ");
  const keyLabel = keyFields.join(" + ");
  const valueLabel = !valueFields.length
    ? ""
    : eqlCompareValueFields.length
      ? ` · values=[${valueFields.join(", ")}]`
      : ` · values=all ${valueFields.length} non-key fields`;
  summary.textContent =
    `Diff A vs B · key=${keyLabel}${valueLabel} · only-A=${onlyA.length}, only-B=${onlyB.length}, ` +
    `both=${both.length}${valueFields.length ? ` (changed=${changed.length})` : ""}` +
    ` · A=[${aLabel}] · B=[${bLabel}]` + ctx;
  if (eqlLiveActive) {
    const badge = document.createElement("span");
    badge.className = `eql-compare-live-badge${eqlLiveTransport === "poll" ? " is-poll" : ""}`;
    badge.textContent =
      eqlLiveTransport === "poll"
        ? `polled ${new Date(eqlLiveLastUpdate || Date.now()).toLocaleTimeString()}`
        : `live ${new Date(eqlLiveLastUpdate || Date.now()).toLocaleTimeString()}`;
    badge.title =
      eqlLiveTransport === "poll"
        ? "This diff re-runs on each poll of the query above"
        : "This diff re-runs on each live update of the query above";
    summary.appendChild(badge);
  }
  panel.appendChild(summary);

  function col(title, items, cls) {
    const d = document.createElement("div");
    d.className = `eql-compare-col ${cls}`;
    d.innerHTML = `<h4>${escapeHtml(title)} (${items.length})</h4>`;
    const ul = document.createElement("ul");
    for (const it of items.slice(0, 500)) {
      const li = document.createElement("li");
      li.textContent = formatCompositeKey(it, keyFields);
      li.title = li.textContent;
      ul.appendChild(li);
    }
    if (items.length > 500) {
      const li = document.createElement("li");
      li.textContent = `… +${items.length - 500} more`;
      ul.appendChild(li);
    }
    d.appendChild(ul);
    panel.appendChild(d);
  }
  col(`Only in A (${aLabel})`, onlyA, "only-a");
  col(`Only in B (${bLabel})`, onlyB, "only-b");
  col(
    valueFields.length ? "In both — same values" : "In both A and B",
    unchanged,
    "both"
  );

  if (valueFields.length) {
    const d = document.createElement("div");
    d.className = "eql-compare-col changed";
    d.innerHTML = `<h4>In both — values differ (${changed.length})</h4>`;
    const ul = document.createElement("ul");
    for (const item of changed.slice(0, 300)) {
      const li = document.createElement("li");
      const keyLine = document.createElement("div");
      keyLine.className = "changed-key";
      keyLine.textContent = formatCompositeKey(item.key, keyFields);
      li.appendChild(keyLine);
      for (const d2 of item.diffs) {
        const row = document.createElement("div");
        row.className = "changed-field";
        row.textContent = `${d2.field}: A=${d2.a || "—"} → B=${d2.b || "—"}`;
        li.appendChild(row);
      }
      ul.appendChild(li);
    }
    if (changed.length > 300) {
      const li = document.createElement("li");
      li.textContent = `… +${changed.length - 300} more`;
      ul.appendChild(li);
    }
    d.appendChild(ul);
    panel.appendChild(d);
  }

  // Live re-diffs rebuild the panel wholesale; without this the user is thrown back
  // to the top of the list on every tick.
  if (live && prevScroll) panel.scrollTop = prevScroll;
}

function initEqlAliasesAndCompare() {
  $("#eql-alias-platform")?.addEventListener("change", () => loadEqlAliases().catch((e) => showOutput(e.message, true)));
  $("#eql-alias-category")?.addEventListener("change", () => renderEqlAliases());
  $("#eql-alias-show-disabled")?.addEventListener("change", () => loadEqlAliases().catch((e) => showOutput(e.message, true)));
  $("#eql-alias-refresh")?.addEventListener("click", () => loadEqlAliases().catch((e) => showOutput(e.message, true)));
  $("#eql-alias-add")?.addEventListener("click", () => openEqlAliasDialog(null));
  $("#eql-alias-form")?.addEventListener("submit", (ev) => saveEqlAliasFromForm(ev));
  $("#eql-alias-trash-toggle")?.addEventListener("click", () => toggleEqlAliasTrash());
  // Wrapped: the click event object must not be read as the options argument.
  $("#eql-compare-run")?.addEventListener("click", () => runEqlCompare());
  $("#eql-compare-follow-live")?.addEventListener("change", () => maybeRefreshCompareFromLive());
  $("#eql-compare-filter")?.addEventListener("input", () => renderCompareNodePicker());
  $("#eql-compare-from-result")?.addEventListener("change", () => renderCompareNodePicker());
  $("#eql-compare-keys-toggle")?.addEventListener("click", () => toggleCompareKeysPanel());
  $("#eql-compare-field-search")?.addEventListener("input", () => renderCompareKeyFieldPickers());
  $("#eql-compare-keys-reset")?.addEventListener("click", () => resetCompareFieldRoles());
  $("#eql-compare-clear")?.addEventListener("click", clearCompareSets);
  $("#eql-compare-refresh-nodes")?.addEventListener("click", () => loadManagedCompareNodes().catch((e) => showOutput(e.message, true)));
  $("#eql-tab-namespace")?.addEventListener("change", () => loadManagedCompareNodes().catch(() => {}));
  // Re-gate on free-form edits so blocking does not wait for a run.
  $("#eql-tab-input")?.addEventListener("change", (ev) => {
    const text = ev.target?.value || "";
    if (!text.trim()) return;
    eqlCompareContextAlias = { platform: "", eql: text };
    refreshComparePlatformGating(text).catch(() => {});
  });
  $("#eql-tab-input")?.addEventListener("input", () => renderEqlTransportNote());
  renderEqlTransportNote();
  renderCompareKeyFieldPickers();
  loadEqlAliases().catch(() => {});
  loadManagedCompareNodes().catch(() => {});
}


/* ===== IP-prefix catalog CRUD (chat) ===== */
let ipcatCache = [];

async function loadIpPrefixCatalog() {
  const platform = $("#ipcat-platform")?.value || "all";
  const showDisabled = $("#ipcat-show-disabled")?.checked;
  const qs = new URLSearchParams();
  if (platform && platform !== "all") qs.set("platform", platform);
  if (!showDisabled) qs.set("enabled_only", "true");
  const body = await api(`/api/ip-prefix-catalog?${qs.toString()}`);
  ipcatCache = body.entries || [];
  renderIpPrefixCatalog(ipcatCache);
}

function renderIpPrefixCatalog(entries) {
  const box = $("#ipcat-groups");
  if (!box) return;
  box.innerHTML = "";
  const showDisabled = $("#ipcat-show-disabled")?.checked;
  const platformFilter = $("#ipcat-platform")?.value || "all";
  const byPlat = {};
  for (const e of entries || []) {
    if (!showDisabled && e.enabled === false) continue;
    if (platformFilter !== "all" && e.platform !== platformFilter) continue;
    const p = e.platform || "normal";
    if (!byPlat[p]) byPlat[p] = [];
    byPlat[p].push(e);
  }
  for (const plat of ["normal", "srl", "sros"]) {
    const list = byPlat[plat];
    if (!list?.length) continue;
    const title = document.createElement("div");
    title.className = "eql-alias-group-title";
    title.textContent = plat.toUpperCase();
    box.appendChild(title);
    const chips = document.createElement("div");
    chips.className = "eql-alias-chips";
    for (const a of list) {
      const chip = document.createElement("div");
      chip.className = "eql-alias-chip" + (a.enabled === false ? " disabled" : "");
      chip.title = a.description || a.eql;
      const label = document.createElement("button");
      label.type = "button";
      label.className = "eql-alias-chip-main";
      label.textContent = a.title || a.id;
      label.onclick = () => {
        const input = $("#eql-tab-input") || $("#eql-query");
        if (input) {
          input.value = a.eql || "";
          input.focus();
        }
        document.querySelector('.tab[data-tab="eql"]')?.click();
      };
      chip.appendChild(label);
      const platTag = document.createElement("span");
      platTag.className = "ipcat-chip-plat";
      platTag.textContent = a.platform;
      chip.appendChild(platTag);
      const edit = document.createElement("button");
      edit.type = "button";
      edit.className = "btn secondary eql-alias-mini";
      edit.textContent = "Edit";
      edit.onclick = () => openIpCatDialog(a);
      chip.appendChild(edit);
      const tog = document.createElement("button");
      tog.type = "button";
      tog.className = "btn secondary eql-alias-mini";
      tog.textContent = a.enabled === false ? "Enable" : "Disable";
      tog.onclick = async () => {
        await api(`/api/ip-prefix-catalog/${encodeURIComponent(a.id)}`, {
          method: "PUT",
          body: JSON.stringify({ enabled: a.enabled === false }),
        });
        await loadIpPrefixCatalog();
      };
      chip.appendChild(tog);
      const del = document.createElement("button");
      del.type = "button";
      del.className = "btn secondary eql-alias-mini";
      del.textContent = "Del";
      del.onclick = async () => {
        if (!confirm(`Delete ${a.title}?`)) return;
        await api(`/api/ip-prefix-catalog/${encodeURIComponent(a.id)}`, { method: "DELETE" });
        await loadIpPrefixCatalog();
      };
      chip.appendChild(del);
      chips.appendChild(chip);
    }
    box.appendChild(chips);
  }
}

function openIpCatDialog(existing) {
  const dlg = $("#ipcat-dialog");
  if (!dlg) return;
  $("#ipcat-dialog-title").textContent = existing ? "Edit IP-prefix query" : "Add IP-prefix query";
  $("#ipcat-edit-id").value = existing?.id || "";
  $("#ipcat-field-title").value = existing?.title || "";
  $("#ipcat-field-platform").value = existing?.platform || "srl";
  $("#ipcat-field-group").value = existing?.group || "general";
  $("#ipcat-field-description").value = existing?.description || "";
  $("#ipcat-field-view").value = existing?.view_key || "";
  $("#ipcat-field-eql").value = existing?.eql || "";
  $("#ipcat-field-enabled").checked = existing?.enabled !== false;
  dlg.showModal();
}

async function saveIpCatFromForm(ev) {
  ev.preventDefault();
  const dlg = $("#ipcat-dialog");
  const submitter = ev.submitter;
  if (submitter?.value === "cancel") {
    dlg?.close();
    return;
  }
  const body = {
    title: $("#ipcat-field-title")?.value?.trim(),
    platform: $("#ipcat-field-platform")?.value || "normal",
    group: $("#ipcat-field-group")?.value?.trim() || "general",
    description: $("#ipcat-field-description")?.value?.trim() || "",
    view_key: $("#ipcat-field-view")?.value?.trim() || null,
    eql: $("#ipcat-field-eql")?.value?.trim(),
    enabled: !!$("#ipcat-field-enabled")?.checked,
  };
  const id = $("#ipcat-edit-id")?.value;
  if (id) {
    await api(`/api/ip-prefix-catalog/${encodeURIComponent(id)}`, { method: "PUT", body: JSON.stringify(body) });
  } else {
    await api("/api/ip-prefix-catalog", { method: "POST", body: JSON.stringify(body) });
  }
  dlg?.close();
  await loadIpPrefixCatalog();
}

function bindIpPrefixCatalogOnce() {
  if (bindIpPrefixCatalogOnce._done) return;
  bindIpPrefixCatalogOnce._done = true;
  $("#ipcat-platform")?.addEventListener("change", () => loadIpPrefixCatalog().catch((e) => showOutput(e.message, true)));
  $("#ipcat-show-disabled")?.addEventListener("change", () => loadIpPrefixCatalog().catch((e) => showOutput(e.message, true)));
  $("#ipcat-refresh")?.addEventListener("click", () => loadIpPrefixCatalog().catch((e) => showOutput(e.message, true)));
  $("#ipcat-add")?.addEventListener("click", () => openIpCatDialog(null));
  $("#ipcat-form")?.addEventListener("submit", (ev) => saveIpCatFromForm(ev));
}

/* ===== Interconnect cards ===== */
function interconnectItemKey(item) {
  return item.compare_key || `${item.kind || "Interconnect"}:${item.namespace || "?"}/${item.name || "?"}`;
}

function interconnectCompareCounts(item) {
  const summary = item.compare_summary || {};
  const fields = summary.fields || {};
  return {
    name: item.name || "—",
    kind: item.kind || "—",
    namespace: item.namespace || "—",
    health: (item.health || {}).label || item.status || "—",
    encapsulation: fields.encapsulation || item.encapsulation || "—",
    controlPlane: fields.controlPlane || item.controlPlane || "—",
    evi: fields.evi || item.evi || "—",
    domainId: fields.domainId || item.domainId || "—",
    importTarget: fields.importTarget || item.importTarget || "—",
    exportTarget: fields.exportTarget || item.exportTarget || "—",
    ref: fields.ref || item.ref || "—",
    nodes: fields.nodes || item.nodes || "—",
    nodeSelectors: fields.nodeSelectors || item.nodeSelectors || "—",
    allowedTunnelTypes: item.allowedTunnelTypes || "—",
  };
}

const INTERCONNECT_DIFF_FIELDS = [
  { key: "kind", label: "Kind" },
  { key: "namespace", label: "Namespace" },
  { key: "health", label: "Health" },
  { key: "encapsulation", label: "Encapsulation" },
  { key: "controlPlane", label: "Control plane" },
  { key: "evi", label: "EVI" },
  { key: "domainId", label: "Domain ID" },
  { key: "importTarget", label: "Import RT" },
  { key: "exportTarget", label: "Export RT" },
  { key: "ref", label: "Ref" },
  { key: "nodes", label: "Nodes" },
  { key: "nodeSelectors", label: "Node selectors" },
  { key: "allowedTunnelTypes", label: "Allowed tunnel types" },
];

function renderInterconnectComparePanel(items, selectedKeys) {
  const panel = document.createElement("div");
  panel.className = "card-compare-panel interconnect-compare-panel hidden";
  const headers = ["Name", "Kind", "Health", "Encap", "EVI", "Domain ID", "Import RT", "Export RT", "Ref", "Nodes"];
  const rows = items.filter((f) => selectedKeys.has(interconnectItemKey(f))).map((item) => {
    const c = interconnectCompareCounts(item);
    const badge = renderHealthBadge(item.health);
    return [c.name, c.kind, badge || c.health, c.encapsulation, c.evi, c.domainId, c.importTarget, c.exportTarget, c.ref, c.nodes];
  });
  panel.appendChild(renderCompareTable(headers, rows));
  return panel;
}

function renderInterconnectDiffPanel(items, selectedKeys) {
  const selected = items.filter((f) => selectedKeys.has(interconnectItemKey(f)));
  const wrap = document.createElement("div");
  wrap.className = "card-diff-panel-wrap hidden";
  wrap.appendChild(renderDiffPanel(INTERCONNECT_DIFF_FIELDS, selected, interconnectCompareCounts));
  return wrap;
}

function refreshInterconnectComparePanel(root) {
  const state = getCardCompareState(root);
  const items = root._interconnectData || [];
  const oldCompare = root.querySelector(".interconnect-compare-panel");
  if (!oldCompare) return;
  const panel = renderInterconnectComparePanel(items, state.compare);
  panel.classList.toggle("hidden", !state.compareView || state.compare.size < 2);
  oldCompare.replaceWith(panel);
  const diffPanel = renderInterconnectDiffPanel(items, state.compare);
  diffPanel.classList.toggle("hidden", !state.compareView || !state.diffView || state.compare.size < 2);
  mountDiffPanel(root, diffPanel, ".interconnect-compare-panel");
}

function applyInterconnectCardLayout(root) {
  applyCardCompareLayout(root, {
    classPrefix: "interconnect",
    rootClass: "interconnect-cards",
    cardSelector: ".interconnect-card",
    itemKeyAttr: "data-interconnect-key",
    refreshComparePanel: refreshInterconnectComparePanel,
  });
}

function renderInterconnectMeta(item) {
  const dl = document.createElement("dl");
  dl.className = "interconnect-meta-grid";
  const pairs = [
    ["Encap", item.encapsulation],
    ["Control", item.controlPlane],
    ["EVI", item.evi],
    ["Domain ID", item.domainId],
    ["Import RT", item.importTarget],
    ["Export RT", item.exportTarget],
    [item.ref_kind || "Ref", item.ref],
    ["Nodes", item.nodes],
    ["Selectors", item.nodeSelectors],
  ];
  for (const [k, v] of pairs) {
    const dt = document.createElement("dt");
    dt.textContent = k;
    const dd = document.createElement("dd");
    dd.textContent = v || "—";
    dl.appendChild(dt);
    dl.appendChild(dd);
  }
  return dl;
}

function renderInterconnectCards(display) {
  if (!display || display.type !== "interconnect_cards") return null;
  const items = display.interconnects || [];
  const root = document.createElement("div");
  root.className = "service-cards interconnect-cards";
  root._interconnectData = items;
  root.appendChild(createCompareToolbar(root, {
    classPrefix: "interconnect",
    hint: "Check Compare on 2+ interconnects to compare side-by-side",
    onCompare: () => {
      const state = getCardCompareState(root);
      if (state.compare.size < 2) return;
      state.compareView = true;
      state.diffView = false;
      applyInterconnectCardLayout(root);
    },
    onBack: () => {
      const state = getCardCompareState(root);
      state.compareView = false;
      state.diffView = false;
      applyInterconnectCardLayout(root);
    },
    onRunDiff: () => {
      const state = getCardCompareState(root);
      state.diffView = !state.diffView;
      applyInterconnectCardLayout(root);
      if (state.diffView) {
        requestAnimationFrame(() => {
          root.querySelector(".card-diff-panel-wrap:not(.hidden)")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
        });
      }
    },
  }));
  root.appendChild(renderInterconnectComparePanel(items, new Set()));
  root.appendChild(renderInterconnectDiffPanel(items, new Set()));
  const grid = document.createElement("div");
  grid.className = "interconnect-cards-grid resource-cards-grid service-cards-grid";
  for (const item of items) {
    const itemKey = interconnectItemKey(item);
    const card = document.createElement("article");
    card.className = "service-card interconnect-card";
    card.dataset.interconnectName = item.name || "";
    card.dataset.interconnectKey = itemKey;
    card.dataset.family = item.family || "";
    const header = document.createElement("header");
    header.className = "resource-detail-header";
    header.appendChild(createCompareCheckbox(root, itemKey, {
      classPrefix: "interconnect",
      onChange: () => applyInterconnectCardLayout(root),
    }));
    const titleWrap = document.createElement("div");
    titleWrap.className = "resource-detail-title-wrap";
    const title = document.createElement("h4");
    title.className = "resource-detail-title";
    title.textContent = item.name || "—";
    const meta = document.createElement("div");
    meta.className = "resource-detail-subtitle";
    meta.textContent = `${item.kind || ""} · ${item.namespace || "—"}`;
    titleWrap.appendChild(title);
    titleWrap.appendChild(meta);
    header.appendChild(titleWrap);
    // No header health badge on DCI — oper-state is already in the card body/chips.
    if (item.name && item.name !== "—") {
      header.appendChild(createCardActions({
        resourceType: item.resource_type || resourceTypeForItem(item, item.kind),
        name: item.name,
      }));
    }
    card.appendChild(header);
    const chips = renderStatusChips(item.chips);
    if (chips) {
      chips.className = "status-chip-grid";
      card.appendChild(chips);
    }
    const body = document.createElement("div");
    body.className = "service-card-body interconnect-card-body";
    body.appendChild(renderInterconnectMeta(item));
    const byKind = {};
    for (const c of item.components || []) {
      const k = c.kind || "Other";
      if (!byKind[k]) byKind[k] = [];
      byKind[k].push(c);
    }
    for (const [kind, comps] of Object.entries(byKind)) {
      const list = document.createElement("div");
      list.className = "service-chip-list drill-host";
      comps.forEach((c) => {
        const bits = [c.name];
        if (c.detail && c.detail !== "—") bits.push(c.detail);
        if (c.status && c.status !== "—") bits.push(c.status);
        const chipItem = {
          ...c,
          name: item.name,
          resource_type: item.resource_type,
          kind: item.kind,
        };
        list.appendChild(makeDrillableChip(bits.join(" · "), chipItem, item.kind));
      });
      body.appendChild(createCollapsibleSection(kind, comps.length, list, { open: false }));
    }
    card.appendChild(body);
    grid.appendChild(card);
  }
  root.appendChild(grid);
  getCardCompareState(root);
  applyInterconnectCardLayout(root);
  return root;
}

