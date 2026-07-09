const $ = (sel) => document.querySelector(sel);
const output = $("#output");
let selectedTool = null;
let selectedPrompt = null;
let cachedTransactions = [];
let selectedTransactionId = null;
let chatInFlight = false;
let chatRequestCounter = 0;
let sendChatPromise = null;
let chatSubmitLock = false;
let lastChatSubmitKey = "";
let lastChatSubmitAt = 0;
let lastToolResult = null;
let showingRawOutput = false;

const EQL_EXAMPLE = ".namespace.resources.cr.core_eda_nokia_com.v1.toponode";
// Verified via API; alarms example also works: EQL_EXAMPLE_ALARMS

const EQL_EXAMPLE_ALARMS = '.namespace.alarms.v1.alarm where (cleared = "false")';

let crCatalogTypes = null;
let cachedNamespaces = null;

let authState = { auth_enabled: false, logged_in: false, user: null };

function showLoginModal(message = "") {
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
  $("#login-modal")?.classList.add("hidden");
}

function updateAuthUI(auth) {
  authState = { ...authState, ...auth };
  const controls = $("#auth-controls");
  const loginBtn = $("#auth-login-btn");
  const userEl = $("#auth-user");
  if (!auth?.auth_enabled) {
    controls?.classList.add("hidden");
    loginBtn?.classList.add("hidden");
    return;
  }
  if (auth.logged_in) {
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
  window.location.href = "/api/auth/login";
}

$("#auth-login-btn")?.addEventListener("click", () => startKeycloakLogin());
$("#login-cancel")?.addEventListener("click", () => hideLoginModal());
$("#auth-logout")?.addEventListener("click", async () => {
  try {
    await api("/api/auth/logout", { method: "POST" });
    updateAuthUI({ auth_enabled: true, logged_in: false, user: null });
    showLoginModal();
  } catch (e) {
    showOutput(e.message, true);
  }
});

async function loadAuthConfig() {
  try {
    const res = await fetch("/api/auth/config");
    const auth = await res.json();
    updateAuthUI(auth);
    if (auth.auth_enabled && !auth.logged_in && new URLSearchParams(window.location.search).get('login_error')) showLoginModal(new URLSearchParams(window.location.search).get('login_error'));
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
  if (toggle) toggle.textContent = "Raw JSON";
}

async function showToolOutput(toolName, result, isError = false) {
  if (isError) {
    showOutput(result, true);
    return;
  }
  try {
    const display = await api("/api/tools/format", {
      method: "POST",
      body: JSON.stringify({ name: toolName, result }),
    });
    if (!display || display.type === "error") {
      showOutput(result, Boolean(result?.isError));
      return;
    }
    renderToolOutputDisplay(display, result);
  } catch {
    showOutput(result, Boolean(result?.isError));
  }
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    credentials: "same-origin",
    ...options,
  });
  const body = await res.json().catch(() => ({}));
  if (res.status === 401 && authState.auth_enabled) {
    updateAuthUI({ auth_enabled: true, logged_in: false, user: null });
    showLoginModal(body.detail || "Login required");
    throw new Error(formatApiError(body.detail, "Login required"));
  }
  if (!res.ok) throw new Error(formatApiError(body.detail, res.statusText));
  return body;
}

async function loadStatus() {
  const el = $("#status");
  try {
    const s = await api("/api/status");
    if (s.auth) updateAuthUI(s.auth);
    if (!s.connected) throw new Error(s.error || "Not connected");
    const user = s.auth?.user?.username || s.user;
    el.textContent = user
      ? `Connected · ${s.host} · ${user} · ${s.tool_count} tools`
      : `Connected · ${s.host} · ${s.tool_count} tools`;
    el.className = "status ok";
  } catch (e) {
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
    if (toggle) toggle.textContent = "Formatted";
  } else {
    rich?.classList.remove("hidden");
    output?.classList.add("hidden");
    if (toggle) toggle.textContent = "Raw JSON";
  }
});

initChatPromptAutocomplete();

(async function init() {
  try {
    await loadAuthConfig();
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
  if (!/where/i.test(query)) return `${query} where ${clause}`;
  const openParen = query.match(/where\s*\(/i);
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

function populateCrTypeSelect(selectId, prefix, preferredKey = "toponode") {
  const sel = $(selectId);
  if (!sel || !crCatalogTypes?.length) return;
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
  sel.onchange = () => applyCrPreset(prefix, sel.value);
  const keys = crCatalogTypes.map((c) => c.key);
  const pick = keys.includes(preferredKey) ? preferredKey : keys[0];
  if (pick) sel.value = pick;
  applyCrPreset(prefix, sel.value);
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
    $("#eql-tool-form")?.classList.remove("hidden");
    const eqlInput = $("#eql-query");
    if (eqlInput && !eqlInput.value.trim()) eqlInput.value = EQL_EXAMPLE;
    await loadEqlNamespaces().catch(() => {});
  } else if (tool.name === "list-workflows") {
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
    const s = await api("/api/chat/status");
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
    const table = renderDisplayTable(d);
    if (table) {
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
  const log = $("#chat-log");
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
  if (send) send.disabled = true;
  input.value = "";

  chatHistory.push({ role: "user", content: text });
  const userBubble = appendChatBubble("user", text);
  const thinking = appendChatBubble("assistant", "Thinking…", "thinking");

  try {
    const requestId = `chat-${Date.now()}-${++chatRequestCounter}`;
    const result = await api("/api/chat", {
      method: "POST",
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
    if (result.suggestions?.length) {
      appendSuggestionChips(result.suggestions);
    }
    appendToolTrace(result.tool_trace);
    const out = { reply: result.reply, tables: (result.formatted_tables || []).map((t) => t.title), tools: (result.tool_trace || []).map((t) => t.name) };
    showOutput(out);
  } catch (e) {
    thinking?.remove();
    appendChatBubble("assistant", e.message, "error");
    showOutput(e.message, true);
  } finally {
    chatInFlight = false;
    const s = await api("/api/chat/status").catch(() => ({ configured: false }));
    if (send) send.disabled = !s.configured;
  }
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
