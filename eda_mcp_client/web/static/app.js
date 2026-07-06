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



function showOutput(data, isError = false) {
  if (!output) return;
  const text = typeof data === "string" ? data : JSON.stringify(data, null, 2);
  output.textContent = text;
  output.style.color = isError ? "#f85149" : "#e8eef7";
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(formatApiError(body.detail, res.statusText));
  return body;
}

async function loadStatus() {
  const el = $("#status");
  try {
    const s = await api("/api/status");
    if (!s.connected) throw new Error(s.error || "Not connected");
    el.textContent = `Connected · ${s.host} · ${s.tool_count} tools`;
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
    li.onclick = () => onClick(item, li);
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
    configureToolWorkspace(tool);
  }, (t) => t.name);
}

async function loadResources() {
  const data = await api("/api/resources");
  const items = [
    ...data.resources.map((r) => ({ ...r, kind: "resource" })),
    ...data.templates.map((t) => ({
      name: t.name,
      description: t.description || t.title,
      uri: t.uriTemplate,
      kind: "template",
    })),
  ];
  renderList($("#resource-list"), items, (item, li) => {
    $("#resource-list li").forEach((n) => n.classList.remove("active"));
    li.classList.add("active");
    $("#resource-uri").value = item.uri;
  }, (i) => i.uri);
}

async function loadPrompts() {
  renderList($("#prompt-list"), await api("/api/prompts"), (prompt, li) => {
    selectedPrompt = prompt;
    $("#prompt-list li").forEach((n) => n.classList.remove("active"));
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
  };
});

setChatLayout(document.querySelector(".tab.active")?.dataset.tab === "chat");

$("#refresh-tools").onclick = () => loadTools().catch((e) => showOutput(e.message, true));
$("#refresh-resources").onclick = () => loadResources().catch((e) => showOutput(e.message, true));
$("#refresh-prompts").onclick = () => loadPrompts().catch((e) => showOutput(e.message, true));
$("#tool-search").oninput = () => loadTools().catch(() => {});

$("#call-tool").onclick = async () => {
  if (!selectedTool) return;
  try {
    const args = JSON.parse($("#tool-args").value || "{}");
    showOutput(await api("/api/tools/call", {
      method: "POST",
      body: JSON.stringify({ name: selectedTool.name, arguments: args }),
    }));
  } catch (e) {
    showOutput(e.message, true);
  }
};

$("#read-resource").onclick = async () => {
  try {
    const uri = $("#resource-uri").value.trim();
    if (!uri) throw new Error("URI required");
    showOutput(await api("/api/resources/read", {
      method: "POST",
      body: JSON.stringify({ uri }),
    }));
  } catch (e) {
    showOutput(e.message, true);
  }
};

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

$("#clear-output").onclick = () => { output.textContent = "Ready."; };

initChatPromptAutocomplete();

(async function init() {
  try {
    await loadStatus();
    await loadChatStatus();
    await Promise.all([loadTools(), loadResources(), loadPrompts()]);
    ensureMcpPrompts().catch(() => {});
  } catch (e) {
    showOutput(e.message, true);
  }
})();


function configureToolWorkspace(tool) {
  const generic = $("#generic-tool-form");
  const txnList = $("#transactions-tool-form");
  const txnDetail = $("#transaction-detail-tool-form");
  generic.classList.add("hidden");
  txnList.classList.add("hidden");
  txnDetail.classList.add("hidden");

  if (tool.name === "get-transactions") {
    txnList.classList.remove("hidden");
    txnDetail.classList.remove("hidden");
    if (selectedTransactionId) $("#txn-detail-id").value = selectedTransactionId;
    if (!cachedTransactions.length) loadTransactionList().catch((e) => showOutput(e.message, true));
    return;
  }
  if (tool.name === "trans-get-result-execution-v3") {
    txnDetail.classList.remove("hidden");
    if (selectedTransactionId) $("#txn-detail-id").value = selectedTransactionId;
    return;
  }
  generic.classList.remove("hidden");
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
let vnetActionInFlight = false;

const VNET_HIDDEN_FIELDS = new Set([
  "evi_pool",
  "vni_pool",
  "tunnel_index_pool",
  "mac_learning_enabled",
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
};

function vnetFieldsForProfile(schema, profileId) {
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
        || (sectionKey === "irb" && profileId === "l2-irb" && f.name === "ipv4_prefix")
        || (sectionKey === "routed_interface" && profileId === "l3-routed-only" && ["interface", "ipv4_prefix"].includes(f.name))
      );
      fields.push({ ...f, section: sectionKey, required });
    }
  }
  const seen = new Set();
  return fields.filter((f) => {
    if (seen.has(f.name)) return false;
    seen.add(f.name);
    return true;
  });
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
  const fields = vnetFieldsForProfile(vnetTemplateSchema, selectedVnetProfile);
  const prev = Object.fromEntries(new FormData(form).entries());
  form.innerHTML = "";
  for (const f of fields) {
    const label = document.createElement("label");
    label.className = f.name === "interface_selectors" ? "field-wide" : "";
    const title = VNET_FIELD_LABELS[f.name] || f.name.replace(/_/g, " ");
    label.innerHTML = `${escapeHtml(title)}${f.required ? " *" : ""}`;
    const input = document.createElement("input");
    input.name = f.name;
    input.placeholder = f.example || f.default || "";
    if (f.type === "integer") input.type = "number";
    if (prev[f.name]) input.value = prev[f.name];
    label.appendChild(input);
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
  for (const [key, value] of new FormData(form).entries()) {
    if (String(value).trim()) args[key] = String(value).trim();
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

$("#refresh-templates")?.addEventListener("click", () => loadVnetTemplates().catch((e) => setVnetTemplateResult(e.message, true)));
$("#vnet-preview-cr")?.addEventListener("click", () => previewVnetTemplate().catch((e) => setVnetTemplateResult(e.message, true)));
$("#vnet-dry-run")?.addEventListener("click", () => dryRunVnetTemplate().catch((e) => setVnetTemplateResult(e.message, true)));
$("#vnet-confirm-apply")?.addEventListener("click", () => confirmVnetTemplate().catch((e) => setVnetTemplateResult(e.message, true)));
