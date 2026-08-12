const $ = (sel) => document.querySelector(sel);
const output = $("#output");
let selectedTool = null;
let selectedPrompt = null;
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

async function runEqlTabQuery(query) {
  const eql = (query ?? $("#eql-tab-input")?.value ?? "").trim();
  if (!eql) throw new Error("EQL query is required");
  const namespace = ($("#eql-tab-namespace")?.value || "").trim();
  const scoped = scopeEqlToNamespace(eql, namespace);
  saveEqlHistory(eql);
  hideEqlSuggest();
  const result = await api("/api/eql/run", {
    method: "POST",
    body: JSON.stringify({ eql: scoped }),
  });
  eqlLastResultRows = extractEqlRows(result);
  populateCompareNodesFromRows(eqlLastResultRows);
  await renderEqlTabResults(result, scoped);
  $("#eql-tab-input")?.focus();
  return result;
}


async function appendChatToolResult(toolName, result) {
  const box = $("#chat-messages");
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
    box.scrollTop = box.scrollHeight;
    showOutput({ tool: toolName, summary: display?.summary || display?.title });
  } catch (e) {
    appendChatBubble("assistant", e.message, "error");
  }
}

async function runEqlFromChat(suggestion) {
  if (!suggestion?.eql && !suggestion?.tool && !suggestion?.arguments?.view) return;
  const tool = suggestion.tool || (suggestion.arguments?.view ? "query_eda_view" : "run_eda_eql");
  if (suggestion.eql) saveEqlHistory(suggestion.eql);
  const result = await api("/api/eql/run", {
    method: "POST",
    body: JSON.stringify({
      tool,
      eql: suggestion.eql,
      arguments: suggestion.arguments || {},
    }),
  });
  await appendChatToolResult(tool, result);
}

function appendEqlSuggestionCards(suggestions) {
  if (!suggestions?.length) return;
  const box = $("#chat-messages");
  if (!box) return;
  const wrap = document.createElement("div");
  wrap.className = "chat-eql-suggestions";
  const title = document.createElement("div");
  title.className = "chat-suggestion-label";
  title.textContent = `EQL options (${suggestions.length}) — pick one:`;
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

  row.appendChild(select);
  row.appendChild(runBtn);
  row.appendChild(tabBtn);
  wrap.appendChild(row);
  wrap.appendChild(desc);
  wrap.appendChild(pathEl);
  box.appendChild(wrap);
  box.scrollTop = box.scrollHeight;
}

function initEqlTab() {
  renderEqlHistory();
  const ns = $("#eql-tab-namespace");
  if (ns && $("#eql-namespace")?.options?.length) {
    ns.innerHTML = $("#eql-namespace").innerHTML;
  }
  if (eqlTabInitialized) {
    loadEqlAliases().catch(() => {});
    return;
  }
  eqlTabInitialized = true;
  initEqlAliasesAndCompare();
  const runEql = () => { hideEqlSuggest(); runEqlTabQuery().catch((e) => showOutput(e.message, true)); };
  $("#eql-run")?.addEventListener("click", runEql);
  $("#eql-run-bottom")?.addEventListener("click", runEql);
  $("#eql-clear")?.addEventListener("click", clearEqlQuery);
  $("#eql-clear-bottom")?.addEventListener("click", clearEqlQuery);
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
  } else {
    controls?.classList.add("hidden");
    loginBtn?.classList.remove("hidden");
    if (userEl) userEl.textContent = "";
  }
}


function startKeycloakLogin() {
  loginModalDismissed = false;
  if (authState?.login_mode === "password") {
    showLoginModal("", true);
    return;
  }
  window.location.href = "/api/auth/login";
}

$("#auth-login-btn")?.addEventListener("click", () => startKeycloakLogin());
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

function showOutput(data, isError = false) {
  if (!output) return;
  resetOutputView();
  const text = typeof data === "string" ? data : JSON.stringify(data, null, 2);
  output.textContent = text;
  output.style.color = isError ? "#f85149" : "#e8eef7";
}

function renderToolOutputDisplay(display, raw) {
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

  const table = renderDisplayTable(display);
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

function renderList(el, items, onClick, getKey) {
  el.innerHTML = "";
  for (const item of items) {
    const li = document.createElement("li");
    li.innerHTML = `<span class="name">${item.name}</span><span class="desc">${item.description || item.title || ""}</span>`;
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

async function loadPrompts() {
  renderList($("#prompt-list"), await api("/api/prompts"), (prompt, li) => {
    selectedPrompt = prompt;
    $("#prompt-list")?.querySelectorAll("li").forEach((n) => n.classList.remove("active"));
    li.classList.add("active");
    $("#prompt-title").textContent = prompt.title || prompt.name;
    $("#prompt-desc").textContent = prompt.description || "";
    const example = {};
    for (const arg of prompt.arguments || []) example[arg.name] = "";
    $("#prompt-args").value = JSON.stringify(example, null, 2);
    $("#get-prompt").disabled = false;
  }, (p) => p.name);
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
    if (tab.dataset.tab === "transactions" && !cachedTransactions.length) {
      loadTransactionList().catch((e) => showOutput(e.message, true));
    }
    if (tab.dataset.tab === "templates") loadVnetTemplates().catch((e) => showOutput(e.message, true));
    if (tab.dataset.tab === "eql") initEqlTab();
    if (tab.dataset.tab === "resources" && !$("#resource-list")?.children.length) {
      loadResources().catch((e) => showOutput(e.message, true));
    }
  };
});

setChatLayout(document.querySelector(".tab.active")?.dataset.tab === "chat");

$("#refresh-tools").onclick = () => loadTools().catch((e) => showOutput(e.message, true));
$("#refresh-resources").onclick = () => loadResources().catch((e) => showOutput(e.message, true));
$("#refresh-prompts").onclick = () => loadPrompts().catch((e) => showOutput(e.message, true));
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

$("#get-prompt").onclick = async () => {
  if (!selectedPrompt) return;
  try {
    const args = JSON.parse($("#prompt-args").value || "{}");
    showOutput(await api("/api/prompts/get", {
      method: "POST",
      body: JSON.stringify({ name: selectedPrompt.name, arguments: args }),
    }));
  } catch (e) {
    showOutput(e.message, true);
  }
};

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




function scopeEqlToNamespace(eql, namespace) {
  const query = (eql || "").trim();
  const ns = (namespace || "").trim();
  if (!query || !ns) return query;
  const safeNs = ns.replace(/"/g, '\"');
  const clause = `(.namespace.name = "${safeNs}")`;
  if (!/\bwhere\b/i.test(query)) return `${query} where ${clause}`;
  const openParen = query.match(/\bwhere\b\s*\(/i);
  if (openParen) {
    const insertAt = openParen.index + openParen[0].length;
    return `${query.slice(0, insertAt)}${clause} AND ${query.slice(insertAt)}`;
  }
  return `${query} AND ${clause}`;
}

async function loadEqlNamespaces(force = false) {
  const sel = $("#eql-namespace");
  if (!sel) return [];
  if (cachedNamespaces?.length && !force) return cachedNamespaces;
  try {
    const data = await api("/api/namespaces");
    cachedNamespaces = data.namespaces || [];
  } catch {
    cachedNamespaces = cachedNamespaces || [];
  }
  const current = sel.value;
  sel.innerHTML = '<option value="">All namespaces (cluster-wide)</option>';
  for (const name of cachedNamespaces) {
    const opt = document.createElement("option");
    opt.value = name;
    opt.textContent = name;
    sel.appendChild(opt);
  }
  if (current && cachedNamespaces.includes(current)) sel.value = current;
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
    return { eql: scopeEqlToNamespace(eql, namespace) };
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

function mergePromptCatalog(live) {
  const byName = new Map(FALLBACK_MCP_PROMPTS.map((p) => [p.name, { ...p, arguments: [...(p.arguments || [])] }]));
  for (const p of live || []) {
    const prev = byName.get(p.name) || { name: p.name, arguments: [] };
    byName.set(p.name, {
      ...prev,
      ...p,
      arguments: (p.arguments && p.arguments.length) ? p.arguments : (prev.arguments || []),
    });
  }
  return [...byName.values()];
}

async function ensureMcpPrompts() {
  if (cachedMcpPrompts.length) return cachedMcpPrompts;
  try {
    const wf = await api("/api/workflows");
    const live = (wf && wf.prompts) ? wf.prompts : await api("/api/prompts");
    cachedMcpPrompts = mergePromptCatalog(Array.isArray(live) ? live : []);
  } catch (_) {
    try {
      const live = await api("/api/prompts");
      cachedMcpPrompts = mergePromptCatalog(Array.isArray(live) ? live : []);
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
  const promptComplete = prompt && (afterPrompt === "" || afterPrompt.startsWith(" ") || afterPrompt.startsWith("\t"));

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
  const st = getRunCommandState(text, cursor);
  return st && st.phase === "prompt" ? st : null;
}

function getPromptArgContext(text, cursor) {
  const st = getRunCommandState(text, cursor);
  if (!st || st.phase !== "args" || !st.prompt) return null;
  let candidates = getRemainingArgCandidates(st);
  if (st.argPartial) {
    candidates = candidates.filter((a) => (a.name || "").toLowerCase().startsWith(st.argPartial));
  }
  if (!candidates.length) return null;
  return {
    mode: "arg",
    promptName: st.promptName,
    candidates,
    replaceStart: st.replaceStart,
    replaceEnd: st.replaceEnd,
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
  const q = (query || "").toLowerCase();
  return cachedMcpPrompts.filter((p) => {
    const name = (p.name || "").toLowerCase();
    const desc = (p.description || "").toLowerCase();
    if (!q) return true;
    return name.includes(q) || name.replace(/-/g, " ").includes(q) || desc.includes(q);
  });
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
  setTimeout(() => updatePromptSuggest().catch(() => {}), 0);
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
  applyPromptSuggestion(active.dataset.name);
  return true;
}

async function updatePromptSuggest() {
  const input = $("#chat-input");
  if (!input) return;
  const cursor = input.selectionStart ?? input.value.length;
  await ensureMcpPrompts();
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
  if (st.phase === "args" && st.prompt) {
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
      return;
    }
  }
  hidePromptSuggest();
}

function initChatPromptAutocomplete() {
  const input = $("#chat-input");
  if (!input || input.dataset.promptAc) return;
  input.dataset.promptAc = "1";
  const refresh = () => updatePromptSuggest().catch(() => {});
  input.addEventListener("input", refresh);
  input.addEventListener("keyup", refresh);
  input.addEventListener("click", refresh);
  input.addEventListener("blur", () => {
    setTimeout(hidePromptSuggest, 400);
  });
  input.addEventListener("focus", () => updatePromptSuggest().catch(() => {}));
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
      el.textContent = `Ollama not running — install from ollama.com, then: ollama pull ${s.model}`;
      if (send) send.disabled = true;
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

function shouldShowVlanId(c) {
  const t = String(c?.iface_type || c?.type || "").toLowerCase();
  if (t === "loopback" || t === "system") return false;
  return Boolean(c?.vlan_id && c.vlan_id !== "—");
}

function renderHealthBadge(health) {
  if (!health) return null;
  const span = document.createElement("span");
  const level = health.level || "unknown";
  span.className = `health-badge health-${level}`;
  span.textContent = health.label || level;
  return span;
}

function renderStatusChips(chips) {
  if (!chips?.length) return null;
  const row = document.createElement("div");
  row.className = "status-chip-row";
  chips.forEach((c) => {
    const chip = document.createElement("span");
    chip.className = `status-chip tone-${c.tone || "neutral"}`;
    chip.textContent = `${c.label}: ${c.value}`;
    row.appendChild(chip);
  });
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

async function drillDownResource(resourceType, name, anchorEl) {
  if (!resourceType || !name) return;
  const fabricCard = anchorEl?.closest(".fabric-card");
  const fabricRoot = anchorEl?.closest(".fabric-cards");
  if (fabricCard && fabricRoot) {
    const fabricName = fabricCard.dataset.fabricName;
    if (fabricName) setFabricFocus(fabricRoot, fabricName);
    return drillDownInFabricDrawer(resourceType, name, anchorEl);
  }
  const host = anchorEl?.closest(".service-chip-list, .cr-list-cards, .service-card-body, .standalone-list")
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
    anchorEl.insertAdjacentElement("afterend", panel);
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
  const root = document.createElement("div");
  root.className = "service-cards cr-list-cards drill-host";
  for (const item of display.cards || []) {
    const card = document.createElement("article");
    card.className = "service-card cr-list-card";
    const header = document.createElement("header");
    header.className = "resource-detail-header";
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
    const badge = renderHealthBadge(item.health);
    if (badge) header.appendChild(badge);
    card.appendChild(header);
    const chips = renderStatusChips(item.chips);
    if (chips) {
      chips.className = "status-chip-grid";
      card.appendChild(chips);
    }
    const drillBtn = makeDrillableChip("View detail", item, display.kind);
    drillBtn.className = "service-chip drillable drill-primary";
    card.appendChild(drillBtn);
    root.appendChild(card);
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
      const fabBtn = document.createElement("button");
      fabBtn.type = "button";
      fabBtn.className = "fabric-drill-title";
      fabBtn.title = "View fabric detail";
      fabBtn.textContent = "Detail";
      fabBtn.onclick = (ev) => {
        ev.stopPropagation();
        setFabricFocus(root, fabric.name);
        drillDownResource("fabric", fabric.name, fabBtn);
      };
      header.appendChild(fabBtn);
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
    header.appendChild(titleWrap);
    const badge = renderHealthBadge(vnet.health);
    if (badge) header.appendChild(badge);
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
        if (c.evi && c.evi !== "—") bits.push(`EVI ${c.evi}`);
        if (c.vni && c.vni !== "—") bits.push(`VNI ${c.vni}`);
        if (shouldShowVlanId(c)) bits.push(`VLAN ${c.vlan_id}`);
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

function renderDisplayTable(display) {
  if (!display || display.type !== "table" || !display.headers?.length) return null;
  const table = document.createElement("table");
  table.className = "chat-table";
  const thead = document.createElement("thead");
  const hr = document.createElement("tr");
  display.headers.forEach((h) => { const th = document.createElement("th"); th.textContent = h; hr.appendChild(th); });
  thead.appendChild(hr);
  table.appendChild(thead);
  const tbody = document.createElement("tbody");
  (display.rows || []).forEach((row) => {
    const tr = document.createElement("tr");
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
    appendFormattedTables(result.tool_trace);
    appendRichBubble("assistant", result.reply || "(no response)");
    if (result.eql_suggestions?.length) {
      appendEqlSuggestionCards(result.eql_suggestions);
    }
    if (result.suggestions?.length) {
      appendSuggestionChips(result.suggestions);
    }
    appendToolTrace(result.tool_trace);
    const out = { reply: result.reply, tables: (result.formatted_tables || []).map((t) => t.title), tools: (result.tool_trace || []).map((t) => t.name) };
    showOutput(out);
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
    workflowPending = null;
    workflowApplied = null;
    const box = $("#chat-messages");
    if (box) {
      box.innerHTML = `<div class="chat-bubble assistant"><p>Ask about your EDA cluster, transactions, MCP tools, or external docs. I can call MCP tools and search the web.</p></div>`;
    }
  });
}

document.querySelectorAll(".tab").forEach((tab) => {
  const orig = tab.onclick;
  tab.addEventListener("click", () => {
    if (tab.dataset.tab === "chat") {
      loadChatStatus().catch(() => {});
      ensureMcpPrompts().catch(() => {});
    }
  });
});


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
    label.innerHTML = `${escapeHtml(title)}${f.required ? " *" : ""}`;
    const readOnly = f.editable === false;
    if (f.type === "dropdown") {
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
    if (result.formatted_tables?.length) appendFormattedTables(result.tool_trace || []);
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
    if (result.formatted_tables?.length) appendFormattedTables(result.tool_trace || []);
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
  return row?.[".namespace.node.name"] || row?.node || row?.["node-name"] || "";
}

function eqlGuessCompareKey(rows) {
  if (!rows?.length) return "ipv4-prefix";
  const keys = Object.keys(rows[0] || {});
  const preferred = [
    "ipv4-prefix",
    "ip-prefix",
    ".namespace.node.sros.state.service.vprn.route-table.unicast.ipv4.route.ipv4-prefix",
    ".namespace.node.sros.state.router.ldp.bindings.active.prefixes.ip-prefix",
    "prefix",
    "name",
  ];
  for (const k of preferred) if (keys.includes(k)) return k;
  const hit = keys.find((k) => /prefix|fec|route/i.test(k) && !k.includes(".namespace.node.name"));
  return hit || keys.find((k) => k !== ".namespace.node.name") || "ipv4-prefix";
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
  const categoryOrder = ["routes", "evpn", "ldp", "tunnels", "alarms", "wan", "fabric", "ops", "mpls", "general"];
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

function applyEqlAlias(alias, runNow) {
  const input = $("#eql-tab-input");
  if (!input || !alias?.eql) return;
  input.value = alias.eql;
  input.focus();
  hideEqlSuggest();
  showOutput({ alias: alias.alias, eql: alias.eql, platform: alias.platform, category: alias.category });
  eqlCompareContextAlias = alias;
  if (runNow) runEqlTabQuery(alias.eql).catch((e) => showOutput(e.message, true));
}

function openEqlAliasDialog(existing = null) {
  const dlg = $("#eql-alias-dialog");
  if (!dlg) return;
  eqlAliasDialogMode = existing ? "edit" : "create";
  $("#eql-alias-dialog-title").textContent = existing ? "Edit alias" : "Add alias";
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
let eqlCompareSelected = new Set();
let eqlCompareContextAlias = null;

function populateCompareNodesFromRows(rows) {
  eqlResultNodeSet = new Set(rows.map(eqlRowNode).filter(Boolean));
  if (eqlResultNodeSet.size) {
    for (const n of eqlResultNodeSet) eqlCompareSelected.add(n);
  }
  if (!$("#eql-compare-key")?.value) {
    const keyInput = $("#eql-compare-key");
    if (keyInput) keyInput.placeholder = eqlGuessCompareKey(rows);
  }
  renderCompareNodePicker();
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
  renderCompareNodePicker();
}

function renderCompareNodePicker() {
  const box = $("#eql-compare-nodes");
  if (!box) return;
  const filter = ($("#eql-compare-filter")?.value || "").trim().toLowerCase();
  const names = new Map();
  for (const n of eqlManagedNodes) {
    if (!n?.name) continue;
    names.set(n.name, n);
  }
  for (const n of eqlResultNodeSet) {
    if (!names.has(n)) names.set(n, { name: n, os: "", state: "", fromResult: true });
  }
  let list = [...names.values()].sort((a, b) => a.name.localeCompare(b.name));
  if (filter) {
    list = list.filter(
      (n) => n.name.toLowerCase().includes(filter) || String(n.os || "").toLowerCase().includes(filter)
    );
  }

  box.innerHTML = "";
  if (!list.length) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = "No managed nodes yet — click ↻ nodes or run an EQL query.";
    box.appendChild(empty);
    return;
  }
  for (const n of list) {
    const lab = document.createElement("label");
    if (eqlResultNodeSet.has(n.name)) lab.classList.add("from-result");
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.value = n.name;
    cb.checked = eqlCompareSelected.has(n.name);
    cb.addEventListener("change", () => {
      if (cb.checked) eqlCompareSelected.add(n.name);
      else eqlCompareSelected.delete(n.name);
    });
    lab.appendChild(cb);
    lab.appendChild(document.createTextNode(n.name));
    if (n.os) {
      const os = document.createElement("span");
      os.className = "node-os";
      os.textContent = n.os;
      lab.appendChild(os);
    }
    box.appendChild(lab);
  }
}

function applyComparePreset() {
  const preset = $("#eql-compare-preset")?.value || "";
  const allNames = [...document.querySelectorAll("#eql-compare-nodes input")].map((el) => el.value);
  if (preset === "clear") {
    eqlCompareSelected = new Set();
  } else if (preset === "result") {
    eqlCompareSelected = new Set(eqlResultNodeSet);
  } else if (preset === "dc1") {
    eqlCompareSelected = new Set(["dc-gw-1", "dc-gw-2"]);
  } else if (preset === "dc2") {
    eqlCompareSelected = new Set(["dc-gw-3", "dc-gw-4"]);
  } else if (preset === "dcgw-all") {
    eqlCompareSelected = new Set(allNames.filter((v) => /^dc-gw-/.test(v)));
  } else {
    return;
  }
  renderCompareNodePicker();
}

function runEqlCompare() {
  const rows = eqlLastResultRows;
  const panel = $("#eql-compare-results");
  if (!panel) return;
  if (!rows.length) {
    panel.classList.remove("hidden");
    panel.innerHTML = `<div class="eql-compare-summary">No EQL result yet — run a query / alias first.</div>`;
    return;
  }
  const selected = [...document.querySelectorAll("#eql-compare-nodes input:checked")].map((el) => el.value);
  eqlCompareSelected = new Set(selected);
  if (selected.length < 2) {
    panel.classList.remove("hidden");
    panel.innerHTML = `<div class="eql-compare-summary">Select at least two nodes to compare.</div>`;
    return;
  }
  const keyField = ($("#eql-compare-key")?.value || "").trim() || eqlGuessCompareKey(rows);
  const sets = {};
  for (const n of selected) sets[n] = new Set();
  for (const row of rows) {
    const n = eqlRowNode(row);
    if (!sets[n]) continue;
    const key = row[keyField];
    if (key === undefined || key === null || key === "") continue;
    sets[n].add(String(key));
  }
  const a = selected[0];
  const b = selected[1];
  const setA = sets[a] || new Set();
  const setB = sets[b] || new Set();
  const onlyA = [...setA].filter((k) => !setB.has(k)).sort();
  const onlyB = [...setB].filter((k) => !setA.has(k)).sort();
  const both = [...setA].filter((k) => setB.has(k)).sort();
  const allKeys = new Set();
  for (const n of selected) for (const k of sets[n]) allKeys.add(k);
  const missingByNode = {};
  for (const n of selected) {
    missingByNode[n] = [...allKeys].filter((k) => !sets[n].has(k)).sort();
  }

  panel.classList.remove("hidden");
  panel.innerHTML = "";
  const summary = document.createElement("div");
  summary.className = "eql-compare-summary";
  const ctx = eqlCompareContextAlias?.alias ? ` · alias=${eqlCompareContextAlias.alias}` : "";
  summary.textContent = `Key=${keyField} · ${a} vs ${b}: only-${a}=${onlyA.length}, only-${b}=${onlyB.length}, both=${both.length}` +
    (selected.length > 2 ? ` · nodes=${selected.join(", ")}` : "") + ctx;
  panel.appendChild(summary);

  function col(title, items, cls) {
    const d = document.createElement("div");
    d.className = `eql-compare-col ${cls}`;
    d.innerHTML = `<h4>${escapeHtml(title)} (${items.length})</h4>`;
    const ul = document.createElement("ul");
    for (const it of items.slice(0, 500)) {
      const li = document.createElement("li");
      li.textContent = it;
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
  col(`Only in ${a}`, onlyA, "only-a");
  col(`Only in ${b}`, onlyB, "only-b");
  col("In both", both, "both");
  if (selected.length > 2) {
    for (const n of selected) {
      col(`Missing on ${n}`, missingByNode[n] || [], "only-a");
    }
  }
}

function initEqlAliasesAndCompare() {
  $("#eql-alias-platform")?.addEventListener("change", () => loadEqlAliases().catch((e) => showOutput(e.message, true)));
  $("#eql-alias-category")?.addEventListener("change", () => renderEqlAliases());
  $("#eql-alias-show-disabled")?.addEventListener("change", () => loadEqlAliases().catch((e) => showOutput(e.message, true)));
  $("#eql-alias-refresh")?.addEventListener("click", () => loadEqlAliases().catch((e) => showOutput(e.message, true)));
  $("#eql-alias-add")?.addEventListener("click", () => openEqlAliasDialog(null));
  $("#eql-alias-form")?.addEventListener("submit", (ev) => saveEqlAliasFromForm(ev));
  $("#eql-alias-trash-toggle")?.addEventListener("click", () => toggleEqlAliasTrash());
  $("#eql-compare-preset")?.addEventListener("change", applyComparePreset);
  $("#eql-compare-run")?.addEventListener("click", runEqlCompare);
  $("#eql-compare-filter")?.addEventListener("input", () => renderCompareNodePicker());
  $("#eql-compare-refresh-nodes")?.addEventListener("click", () => loadManagedCompareNodes().catch((e) => showOutput(e.message, true)));
  $("#eql-tab-namespace")?.addEventListener("change", () => loadManagedCompareNodes().catch(() => {}));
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
    importTarget: fields.importTarget || item.importTarget || "—",
    exportTarget: fields.exportTarget || item.exportTarget || "—",
    ref: fields.ref || item.ref || "—",
    nodes: fields.nodes || item.nodes || "—",
    nodeSelectors: fields.nodeSelectors || item.nodeSelectors || "—",
  };
}

const INTERCONNECT_DIFF_FIELDS = [
  { key: "kind", label: "Kind" },
  { key: "namespace", label: "Namespace" },
  { key: "health", label: "Health" },
  { key: "encapsulation", label: "Encapsulation" },
  { key: "controlPlane", label: "Control plane" },
  { key: "evi", label: "EVI" },
  { key: "importTarget", label: "Import RT" },
  { key: "exportTarget", label: "Export RT" },
  { key: "ref", label: "Ref" },
  { key: "nodes", label: "Nodes" },
  { key: "nodeSelectors", label: "Node selectors" },
];

function renderInterconnectComparePanel(items, selectedNames) {
  const panel = document.createElement("div");
  panel.className = "card-compare-panel interconnect-compare-panel hidden";
  const headers = ["Name", "Kind", "Health", "Encap", "EVI", "Import RT", "Export RT", "Ref", "Nodes"];
  const rows = items.filter((f) => selectedNames.has(f.name)).map((item) => {
    const c = interconnectCompareCounts(item);
    const badge = renderHealthBadge(item.health);
    return [c.name, c.kind, badge || c.health, c.encapsulation, c.evi, c.importTarget, c.exportTarget, c.ref, c.nodes];
  });
  panel.appendChild(renderCompareTable(headers, rows));
  return panel;
}

function renderInterconnectDiffPanel(items, selectedNames) {
  const selected = items.filter((f) => selectedNames.has(f.name));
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
  oldCompare.replaceWith(panel);
  const oldDiff = root.querySelector(".card-diff-panel-wrap");
  if (oldDiff) {
    const diff = renderInterconnectDiffPanel(items, state.compare);
    oldDiff.replaceWith(diff);
  }
}

function applyInterconnectCardLayout(root) {
  applyCardCompareLayout(root, {
    classPrefix: "interconnect",
    rootClass: "interconnect-cards",
    cardSelector: ".interconnect-card",
    itemKeyAttr: "data-interconnect-name",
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
    },
  }));
  root.appendChild(renderInterconnectComparePanel(items, new Set()));
  root.appendChild(renderInterconnectDiffPanel(items, new Set()));
  const grid = document.createElement("div");
  grid.className = "interconnect-cards-grid resource-cards-grid service-cards-grid";
  for (const item of items) {
    const card = document.createElement("article");
    card.className = "service-card interconnect-card";
    card.dataset.interconnectName = item.name || "";
    card.dataset.family = item.family || "";
    const header = document.createElement("header");
    header.className = "resource-detail-header";
    header.appendChild(createCompareCheckbox(root, item.name, {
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
    const badge = renderHealthBadge(item.health);
    if (badge) header.appendChild(badge);
    card.appendChild(header);
    const chips = renderStatusChips(item.chips);
    if (chips) {
      chips.className = "status-chip-grid";
      card.appendChild(chips);
    }
    card.appendChild(renderInterconnectMeta(item));
    if (item.name) {
      const drill = makeDrillableChip("View CR", item, item.kind || item.resource_type);
      drill.className = "service-chip drillable drill-primary";
      card.appendChild(drill);
    }
    grid.appendChild(card);
  }
  root.appendChild(grid);
  getCardCompareState(root);
  applyInterconnectCardLayout(root);
  return root;
}

