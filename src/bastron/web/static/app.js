const $ = (id) => document.getElementById(id);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));

const TOKEN_KEY = "bastron.api.token";
const SEVERITY_ORDER = ["critical", "high", "medium", "low", "info", "unknown"];
const PAGE_META = {
  overview: ["Overview", "Local-first security operations"],
  analyze: ["Workbench", "Deterministic local analysis tools"],
  reports: ["Reports", "Stored findings, exports and downloads"],
  system: ["System", "Runtime metadata and registered tools"]
};

const state = {
  authRequired: false,
  reports: [],
  selectedReportId: null,
  selectedReportTitle: "",
  exports: [],
  stats: null,
  tools: []
};

/* ------------------------------- Utilities ------------------------------- */

function getToken() {
  return sessionStorage.getItem(TOKEN_KEY) || "";
}

function setToken(value) {
  if (value) {
    sessionStorage.setItem(TOKEN_KEY, value);
  } else {
    sessionStorage.removeItem(TOKEN_KEY);
  }
}

function authHeaders(extra) {
  const headers = Object.assign({}, extra || {});
  const token = getToken();
  if (token) {
    headers["Authorization"] = "Bearer " + token;
  }
  return headers;
}

function setStatus(id, message, kind) {
  const element = $(id);
  if (!element) return;
  element.textContent = message || "";
  element.className = "tool-status" + (kind ? " " + kind : "");
}

function setAuthStatus(message, kind) {
  const element = $("auth-status");
  if (!element) return;
  element.textContent = message || "";
  element.className = "status-line" + (kind ? " " + kind : "");
}

function toast(message, kind) {
  const region = $("toast-region");
  const node = document.createElement("div");
  node.className = "toast" + (kind ? " " + kind : "");
  node.textContent = message;
  region.appendChild(node);
  window.setTimeout(() => {
    if (node.parentNode) node.parentNode.removeChild(node);
  }, 4200);
}

function showAuth(visible, message) {
  const panel = $("auth-panel");
  if (!panel) return;
  panel.classList.toggle("hidden", !visible);
  if (message) setAuthStatus(message, "warn");
}

function readError(response) {
  return response.text().then((detail) => {
    if (!detail) return response.statusText || "request failed";
    try {
      const parsed = JSON.parse(detail);
      return parsed.detail || detail;
    } catch (error) {
      return detail;
    }
  });
}

async function handleResponse(response) {
  if (response.status === 401 || response.status === 403) {
    showAuth(true, "A valid API token is required.");
    throw new Error(await readError(response));
  }
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return response;
}

async function getJSON(url) {
  const response = await fetch(url, { headers: authHeaders() });
  await handleResponse(response);
  return response.json();
}

async function postJSON(url, body) {
  const response = await fetch(url, {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(body)
  });
  await handleResponse(response);
  return response.json();
}

async function postFile(url, file) {
  const form = new FormData();
  form.append("file", file);
  const response = await fetch(url, { method: "POST", headers: authHeaders(), body: form });
  await handleResponse(response);
  return response.json();
}

function clearNode(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
}

function appendRow(list, key, value) {
  const item = document.createElement("li");
  const left = document.createElement("span");
  const right = document.createElement("span");
  left.textContent = key;
  right.textContent = value == null ? "—" : String(value);
  item.appendChild(left);
  item.appendChild(right);
  list.appendChild(item);
}

function appendPostureRow(container, label, value, stateClass) {
  const row = document.createElement("div");
  row.className = "posture-row";
  const left = document.createElement("span");
  left.className = "label";
  left.textContent = label;
  const right = document.createElement("span");
  right.className = "value" + (stateClass ? " " + stateClass : "");
  right.textContent = value;
  row.appendChild(left);
  row.appendChild(right);
  container.appendChild(row);
}

function basename(path) {
  if (!path) return "";
  const parts = String(path).split(/[/\\]/);
  return parts[parts.length - 1];
}

/* ------------------------------- Findings -------------------------------- */

function severityCounts(findings, summary) {
  const counts = { critical: 0, high: 0, medium: 0, low: 0, info: 0, unknown: 0 };
  if (summary && summary.by_severity) {
    Object.keys(summary.by_severity).forEach((key) => {
      const normalized = String(key).toLowerCase();
      if (Object.prototype.hasOwnProperty.call(counts, normalized)) {
        counts[normalized] = Number(summary.by_severity[key]) || 0;
      }
    });
    return counts;
  }
  (findings || []).forEach((finding) => {
    const key = String((finding && finding.severity) || "unknown").toLowerCase();
    counts[Object.prototype.hasOwnProperty.call(counts, key) ? key : "unknown"] += 1;
  });
  return counts;
}

function renderFindings(hostId, findings, summary, emptyMessage) {
  const host = $(hostId);
  if (!host) return;
  clearNode(host);
  if (!Array.isArray(findings)) return;

  const container = document.createElement("div");
  const counts = severityCounts(findings, summary);
  const summaryRow = document.createElement("div");
  summaryRow.className = "findings-summary";
  SEVERITY_ORDER.forEach((severity) => {
    if (!counts[severity]) return;
    const chip = document.createElement("span");
    chip.className = "sev-count " + severity;
    chip.textContent = severity.toUpperCase() + " " + counts[severity];
    summaryRow.appendChild(chip);
  });
  const total = document.createElement("span");
  total.className = "sev-count";
  total.textContent = "TOTAL " + findings.length;
  summaryRow.appendChild(total);
  container.appendChild(summaryRow);

  if (!findings.length) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    empty.textContent = emptyMessage || "No structured findings were returned.";
    container.appendChild(empty);
    host.appendChild(container);
    return;
  }

  const wrap = document.createElement("div");
  wrap.className = "findings-table-wrap";
  const table = document.createElement("table");
  table.className = "findings";
  const thead = document.createElement("thead");
  const headRow = document.createElement("tr");
  ["Severity", "Rule", "Location", "Message"].forEach((label) => {
    const th = document.createElement("th");
    th.textContent = label;
    headRow.appendChild(th);
  });
  thead.appendChild(headRow);
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  const sorted = findings.slice().sort((a, b) => {
    const ra = SEVERITY_ORDER.indexOf(String((a && a.severity) || "unknown").toLowerCase());
    const rb = SEVERITY_ORDER.indexOf(String((b && b.severity) || "unknown").toLowerCase());
    return (ra < 0 ? 99 : ra) - (rb < 0 ? 99 : rb);
  });
  sorted.forEach((finding) => {
    const row = document.createElement("tr");
    const severity = String((finding && finding.severity) || "unknown").toLowerCase();
    const sevCell = document.createElement("td");
    const badge = document.createElement("span");
    badge.className = "badge " + (SEVERITY_ORDER.indexOf(severity) >= 0 ? severity : "unknown");
    badge.textContent = severity.toUpperCase();
    sevCell.appendChild(badge);
    row.appendChild(sevCell);

    const ruleCell = document.createElement("td");
    ruleCell.className = "rule";
    ruleCell.textContent = (finding && (finding.rule || finding.category)) || "—";
    row.appendChild(ruleCell);

    const locCell = document.createElement("td");
    locCell.className = "loc";
    const file = finding && (finding.file || finding.path);
    const line = finding && finding.line;
    locCell.textContent = file ? basename(file) + (line ? ":" + line : "") : "—";
    if (file) locCell.title = file;
    row.appendChild(locCell);

    const msgCell = document.createElement("td");
    const message = (finding && (finding.message || finding.title || finding.description)) || "Finding";
    const detail = finding && finding.detail;
    msgCell.textContent = detail ? message + " — " + detail : message;
    row.appendChild(msgCell);
    tbody.appendChild(row);
  });
  table.appendChild(tbody);
  wrap.appendChild(table);
  container.appendChild(wrap);
  host.appendChild(container);
}

/* ------------------------------ Navigation ------------------------------- */

function switchPage(page) {
  const target = PAGE_META[page] ? page : "overview";
  $$(".nav-item").forEach((item) => {
    const active = item.dataset.page === target;
    item.classList.toggle("active", active);
    if (active) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  });
  $$(".page").forEach((section) => section.classList.toggle("active", section.id === "page-" + target));
  $("page-title").textContent = PAGE_META[target][0];
  $("page-subtitle").textContent = PAGE_META[target][1];
  if (target === "reports") loadReports().catch(() => {});
  if (target === "system") loadSystem().catch(() => {});
  if (target === "overview") loadOverview().catch(() => {});
  const main = $("main-content");
  if (main && window.scrollY > 0) main.scrollIntoView({ block: "start" });
}

function switchWorkbench(name) {
  const selected = name || "logs";
  $$("#workbench-tabs .subtab").forEach((tab) => {
    const active = tab.dataset.workbench === selected;
    tab.classList.toggle("active", active);
    tab.setAttribute("aria-selected", active ? "true" : "false");
  });
  $$(".workbench-panel").forEach((panel) => panel.classList.toggle("active", panel.id === "wb-" + selected));
}

/* ------------------------------- Overview -------------------------------- */

async function loadVersion() {
  const info = await getJSON("/api/version");
  state.authRequired = Boolean(info.auth_required);
  $("sidebar-version").textContent = "v" + (info.version || "unknown");
  $("top-auth").textContent = state.authRequired ? (getToken() ? "auth: bearer" : "auth: required") : "auth: off";
  if (state.authRequired && !getToken()) {
    showAuth(true, "Enter the configured token to continue.");
  } else if (state.authRequired && getToken()) {
    showAuth(false);
  } else {
    showAuth(false);
  }
  return info;
}

async function loadReadiness() {
  try {
    const ready = await getJSON("/ready");
    let uptime = "";
    if (ready && typeof ready.uptime_seconds === "number") {
      const seconds = Math.floor(ready.uptime_seconds);
      const minutes = Math.floor(seconds / 60);
      uptime = minutes > 0 ? minutes + "m " + (seconds % 60) + "s" : seconds + "s";
    }
    return { ok: ready.status === "ready", uptime: uptime, raw: ready };
  } catch (error) {
    return { ok: false, uptime: "", raw: null };
  }
}

function renderStats(stats) {
  state.stats = stats;
  $("top-model").textContent = "model " + (stats.model || "—");
  $("metric-model").textContent = stats.model || "—";
  $("metric-runtime").textContent = "online";
  $("metric-runtime-foot").textContent = "Dashboard is serving requests";

  const memory = stats.memory || {};
  const reportCount = typeof memory.reports === "number" ? memory.reports : 0;
  $("metric-reports").textContent = String(reportCount);
  $("metric-reports-foot").textContent = stats.memory_enabled ? "SQLite memory enabled" : "Memory disabled";

  const posture = $("overview-posture");
  clearNode(posture);
  appendPostureRow(posture, "Agent state", "ready", "ok");
  appendPostureRow(posture, "Active model", stats.model || "not configured");
  appendPostureRow(posture, "Persistent memory", stats.memory_enabled ? "enabled" : "disabled", stats.memory_enabled ? "ok" : "warn");
  appendPostureRow(posture, "Context messages", String(stats.conversation_messages || 0));
  if (stats.memory_enabled) {
    appendPostureRow(posture, "Stored messages", String(memory.messages || 0));
    appendPostureRow(posture, "Stored reports", String(memory.reports || 0));
    appendPostureRow(posture, "Audit actions", String(memory.actions || 0));
  }

  const services = $("overview-services");
  clearNode(services);
  appendServiceRow(services, "Dashboard API", "reachable", "ok");
  appendServiceRow(services, "Authentication", state.authRequired ? "bearer token enabled" : "token disabled", state.authRequired ? "ok" : "warn");
  appendServiceRow(services, "Local model routing", stats.model || "not configured", stats.model ? "ok" : "bad");
  appendServiceRow(services, "Durable memory", stats.memory_enabled ? "SQLite" : "disabled", stats.memory_enabled ? "ok" : "warn");

  const list = $("stats-list");
  clearNode(list);
  appendRow(list, "Model", stats.model || "—");
  appendRow(list, "Memory", stats.memory_enabled ? "enabled" : "disabled");
  appendRow(list, "Context messages", stats.conversation_messages);
  if (stats.memory_enabled) {
    appendRow(list, "Stored messages", memory.messages);
    appendRow(list, "Stored reports", memory.reports);
    appendRow(list, "Stored notes", memory.notes);
    appendRow(list, "Audit actions", memory.actions);
    appendRow(list, "Summaries", memory.summaries);
    appendRow(list, "Database", memory.db_path || "—");
  }
}

function appendServiceRow(container, name, detail, stateClass) {
  const row = document.createElement("div");
  row.className = "service-row";
  const label = document.createElement("span");
  label.textContent = name;
  const stateText = document.createElement("span");
  stateText.className = "service-state " + (stateClass || "");
  stateText.textContent = detail;
  row.appendChild(label);
  row.appendChild(stateText);
  container.appendChild(row);
}

function renderReportsList(targetId, reports, compact) {
  const host = $(targetId);
  if (!host) return;
  clearNode(host);
  if (!reports.length) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    empty.textContent = "No reports stored yet. Run an analysis to create report history.";
    host.appendChild(empty);
    return;
  }
  reports.forEach((report) => {
    if (compact) {
      const row = document.createElement("div");
      row.className = "report-row";
      const button = document.createElement("button");
      button.type = "button";
      const title = document.createElement("span");
      title.className = "title";
      title.textContent = report.title || report.type || "Report";
      const meta = document.createElement("span");
      meta.className = "meta";
      meta.textContent = (report.type || "report") + " · " + (report.timestamp || "");
      button.appendChild(title);
      button.appendChild(meta);
      button.addEventListener("click", () => {
        switchPage("reports");
        selectReport(report.id);
      });
      row.appendChild(button);
      host.appendChild(row);
    } else {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "list-button" + (state.selectedReportId === report.id ? " active" : "");
      const title = document.createElement("span");
      title.className = "title";
      title.textContent = (report.title || report.type || "Report");
      const meta = document.createElement("span");
      meta.className = "meta";
      meta.textContent = "#" + report.id + " · " + (report.type || "report") + " · " + (report.timestamp || "");
      button.appendChild(title);
      button.appendChild(meta);
      button.addEventListener("click", () => selectReport(report.id));
      host.appendChild(button);
    }
  });
}

async function loadOverview() {
  const version = await loadVersion();
  const readiness = await loadReadiness();
  $("sidebar-health-dot").className = "dot " + (readiness.ok ? "ok" : "bad");
  $("sidebar-health").textContent = readiness.ok ? "Service ready" : "Service unavailable";
  if (readiness.ok) {
    $("metric-runtime").textContent = "online";
    $("metric-runtime-foot").textContent = readiness.uptime ? "Uptime " + readiness.uptime : "Dashboard is serving requests";
  } else {
    $("metric-runtime").textContent = "degraded";
    $("metric-runtime-foot").textContent = "Readiness probe failed";
  }

  if (state.authRequired && !getToken()) {
    $("metric-model").textContent = "locked";
    $("metric-reports").textContent = "—";
    $("metric-tools").textContent = "—";
    return;
  }

  const results = await Promise.allSettled([getJSON("/api/stats"), getJSON("/api/tools"), getJSON("/api/reports?limit=6")]);
  if (results[0].status === "fulfilled") renderStats(results[0].value);
  if (results[1].status === "fulfilled") renderTools(results[1].value);
  if (results[2].status === "fulfilled") {
    const data = results[2].value;
    renderReportsList("overview-reports", data.reports || [], true);
    if (typeof data.total === "number") {
      $("metric-reports").textContent = String(data.total);
    }
  }
  const runtime = $("runtime-list");
  if (runtime) {
    clearNode(runtime);
    appendRow(runtime, "Version", version.version || "—");
    appendRow(runtime, "Authentication", version.auth_required ? "bearer token required" : "disabled on loopback");
    appendRow(runtime, "Uptime", readiness.uptime || "—");
  }
}

async function loadSystem() {
  const version = await loadVersion();
  const readiness = await loadReadiness();
  const results = await Promise.allSettled([getJSON("/api/stats"), getJSON("/api/tools")]);
  if (results[0].status === "fulfilled") renderStats(results[0].value);
  if (results[1].status === "fulfilled") renderTools(results[1].value);
  const runtime = $("runtime-list");
  clearNode(runtime);
  appendRow(runtime, "Version", version.version || "—");
  appendRow(runtime, "Authentication", version.auth_required ? "bearer token required" : "disabled on loopback");
  appendRow(runtime, "Readiness", readiness.ok ? "ready" : "not ready");
  appendRow(runtime, "Uptime", readiness.uptime || "—");
}

function renderTools(data) {
  const tools = (data && data.tools) || [];
  state.tools = tools;
  $("metric-tools").textContent = String(tools.length);
  const list = $("tools-list");
  clearNode(list);
  if (!tools.length) {
    const item = document.createElement("li");
    item.textContent = "No tools registered.";
    list.appendChild(item);
    return;
  }
  tools.forEach((tool) => appendRow(list, tool, "available"));
}

/* ------------------------------- Reports --------------------------------- */

async function loadReports() {
  if (state.authRequired && !getToken()) return;
  const data = await getJSON("/api/reports?limit=50");
  state.reports = data.reports || [];
  $("reports-count").textContent = String(typeof data.total === "number" ? data.total : state.reports.length);
  renderReportsList("reports-list", state.reports, false);
  if (state.reports.length && !state.reports.some((item) => item.id === state.selectedReportId)) {
    await selectReport(state.reports[0].id);
  } else if (state.selectedReportId) {
    await selectReport(state.selectedReportId);
  }
}

async function selectReport(reportId) {
  state.selectedReportId = reportId;
  $$("#reports-list .list-button").forEach((button, index) => {
    const report = state.reports[index];
    if (report) button.classList.toggle("active", report.id === reportId);
  });
  try {
    const report = await getJSON("/api/reports/" + encodeURIComponent(reportId));
    state.selectedReportTitle = report.title || report.type || "Report";
    $("report-detail-title").textContent = state.selectedReportTitle;
    $("report-detail-type").textContent = report.type || "report";
    $("report-detail").textContent = report.content || "(empty report)";
    setStatus("report-status", "", "");
  } catch (error) {
    setStatus("report-status", "Could not load report: " + error.message, "bad");
  }
}

async function exportReport(format) {
  if (state.selectedReportId == null) {
    setStatus("report-status", "Select a stored report first.", "warn");
    return;
  }
  setStatus("report-status", "Exporting " + format.toUpperCase() + "…", "warn");
  try {
    const data = await postJSON("/api/export", {
      format: format,
      report_id: state.selectedReportId,
      title: state.selectedReportTitle
    });
    setStatus("report-status", "Exported " + data.filename + " — starting download.", "ok");
    toast("Exported " + data.filename, "ok");
    await loadExports();
    await downloadExport(data.download_url, data.filename);
  } catch (error) {
    setStatus("report-status", "Export failed: " + error.message, "bad");
    toast("Export failed: " + error.message, "bad");
  }
}

async function loadExports() {
  if (state.authRequired && !getToken()) return;
  const data = await getJSON("/api/exports");
  state.exports = data.exports || [];
  $("exports-count").textContent = String(state.exports.length);
  const host = $("exports-list");
  clearNode(host);
  if (!state.exports.length) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    empty.textContent = "No exported files yet. Export a stored report above.";
    host.appendChild(empty);
    return;
  }
  state.exports.forEach((item) => {
    const row = document.createElement("div");
    row.className = "export-row";
    const left = document.createElement("div");
    const name = document.createElement("div");
    name.className = "name";
    name.textContent = item.name;
    const meta = document.createElement("div");
    meta.className = "meta";
    const kb = Math.max(1, Math.round((item.size || 0) / 1024));
    meta.textContent = kb + " KB · " + (item.modified || "");
    left.appendChild(name);
    left.appendChild(meta);
    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn sm";
    button.textContent = "Download";
    button.addEventListener("click", () => {
      downloadExport(item.download_url, item.name).catch((error) => toast("Download failed: " + error.message, "bad"));
    });
    row.appendChild(left);
    row.appendChild(button);
    host.appendChild(row);
  });
}

async function downloadExport(url, filename) {
  const response = await fetch(url, { headers: authHeaders() });
  await handleResponse(response);
  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = filename || "report";
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
}

/* ------------------------------- Workbench ------------------------------- */

function bindUpload(formId, buttonId, fileInputId, statusId, outputId, findingsId, endpoint, busyLabel, emptyMessage) {
  const form = $(formId);
  if (!form) return;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const file = $(fileInputId).files[0];
    const button = $(buttonId);
    if (!file) {
      setStatus(statusId, "Choose a file first.", "warn");
      return;
    }
    button.disabled = true;
    setStatus(statusId, busyLabel + " " + file.name + "…", "warn");
    try {
      const data = await postFile(endpoint, file);
      $(outputId).textContent = data.report || "(no report text)";
      if (Array.isArray(data.findings)) {
        renderFindings(findingsId, data.findings, data.summary, emptyMessage);
      }
      setStatus(statusId, "Completed: " + file.name, "ok");
      toast("Analysis completed", "ok");
      loadOverview().catch(() => {});
      loadReports().catch(() => {});
    } catch (error) {
      setStatus(statusId, "Error: " + error.message, "bad");
      toast("Analysis failed", "bad");
    } finally {
      button.disabled = false;
    }
  });
}

function bindPassword() {
  const form = $("form-password");
  if (!form) return;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const input = $("password-input");
    const password = input.value;
    const button = $("password-send");
    if (!password) {
      setStatus("password-status", "Enter a password first.", "warn");
      return;
    }
    button.disabled = true;
    setStatus("password-status", "Evaluating…", "warn");
    try {
      const data = await postJSON("/api/password", { password: password });
      $("password-output").textContent = data.report || "";
      renderFindings("password-findings", data.findings || [], data.summary, "No password issues found.");
      if (data.rating) {
        setStatus("password-status", "Rating: " + data.rating + " · score " + data.score + "/10 · " + data.entropy + " bits entropy", "ok");
      } else {
        setStatus("password-status", "Completed.", "ok");
      }
      input.value = "";
    } catch (error) {
      setStatus("password-status", "Error: " + error.message, "bad");
    } finally {
      button.disabled = false;
    }
  });
}

function bindCVE() {
  const form = $("form-cve");
  if (!form) return;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const cve = $("cve-id").value.trim();
    const button = $("cve-send");
    if (!cve) {
      setStatus("cve-status", "Enter a CVE identifier.", "warn");
      return;
    }
    button.disabled = true;
    setStatus("cve-status", "Looking up " + cve + "…", "warn");
    try {
      const data = await postJSON("/api/cve", { cve: cve, live: $("cve-live").checked });
      $("cve-output").textContent = data.report || "";
      setStatus("cve-status", "Completed.", "ok");
    } catch (error) {
      setStatus("cve-status", "Error: " + error.message, "bad");
    } finally {
      button.disabled = false;
    }
  });
}

function bindChat() {
  const form = $("form-chat");
  if (!form) return;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const message = $("chat-message").value.trim();
    const button = $("chat-send");
    if (!message) return;
    button.disabled = true;
    setStatus("chat-status", "Agent is processing…", "warn");
    try {
      const data = await postJSON("/api/chat", { message: message });
      $("chat-output").textContent = data.response || "";
      $("chat-message").value = "";
      setStatus("chat-status", "Completed.", "ok");
      loadOverview().catch(() => {});
    } catch (error) {
      setStatus("chat-status", "Error: " + error.message, "bad");
    } finally {
      button.disabled = false;
    }
  });
}

function bindCVEAndPassword() {
  bindPassword();
  bindCVE();
  bindChat();
}

/* --------------------------------- Auth ---------------------------------- */

async function applyToken(token) {
  setToken(token);
  if (!token) {
    setAuthStatus("Token cleared for this tab.", "warn");
    showAuth(state.authRequired, state.authRequired ? "Enter the configured token to continue." : "");
    $("top-auth").textContent = state.authRequired ? "auth: required" : "auth: off";
    return;
  }
  setAuthStatus("Checking token…", "warn");
  try {
    await getJSON("/api/tools");
    setAuthStatus("Token accepted.", "ok");
    showAuth(false);
    toast("Authentication accepted", "ok");
    await refreshAll();
  } catch (error) {
    setAuthStatus("Token rejected: " + error.message, "bad");
    showAuth(true);
  }
}

/* -------------------------------- Wiring --------------------------------- */

async function refreshAll() {
  const version = await loadVersion();
  if (state.authRequired && !getToken()) {
    showAuth(true, "Enter the configured token to continue.");
    return;
  }
  await Promise.allSettled([loadOverview(), loadReports(), loadExports(), loadSystem()]);
  if (version && version.auth_required) showAuth(false);
}

function bindEvents() {
  $$(".nav-item").forEach((item) => {
    item.addEventListener("click", () => switchPage(item.dataset.page));
  });
  $$("[data-goto]").forEach((item) => {
    item.addEventListener("click", () => {
      switchPage(item.dataset.goto);
      if (item.dataset.workbench) switchWorkbench(item.dataset.workbench);
    });
  });
  $$("#workbench-tabs .subtab").forEach((tab) => {
    tab.addEventListener("click", () => switchWorkbench(tab.dataset.workbench));
  });
  $("global-refresh").addEventListener("click", () => {
    refreshAll().then(() => toast("Refreshed", "ok")).catch((error) => toast(error.message, "bad"));
  });
  $("overview-refresh").addEventListener("click", () => loadOverview().catch((error) => toast(error.message, "bad")));
  $("reports-refresh").addEventListener("click", () => {
    Promise.all([loadReports(), loadExports()]).catch((error) => toast(error.message, "bad"));
  });
  $("system-refresh").addEventListener("click", () => loadSystem().catch((error) => toast(error.message, "bad")));

  $("auth-form").addEventListener("submit", (event) => {
    event.preventDefault();
    applyToken($("auth-token").value.trim());
  });
  $("auth-clear").addEventListener("click", () => {
    $("auth-token").value = "";
    applyToken("");
  });

  bindUpload("form-logs", "log-send", "log-file", "log-status", "log-output", "log-findings", "/api/analyze-log", "Analyzing", "No threat patterns detected.");
  bindUpload("form-code", "code-send", "code-file", "code-status", "code-output", "code-findings", "/api/review-code", "Reviewing", "No review findings returned.");
  bindUpload("form-refactor", "refactor-send", "refactor-file", "refactor-status", "refactor-output", "refactor-findings", "/api/refactor", "Analyzing", "No refactoring suggestions returned.");
  bindUpload("form-sast", "sast-send", "sast-file", "sast-status", "sast-output", "sast-findings", "/api/sast", "Scanning", "No static-analysis findings.");
  bindUpload("form-deps", "deps-send", "deps-file", "deps-status", "deps-output", "deps-findings", "/api/deps", "Auditing", "No dependency advisories found.");
  bindUpload("form-pcap", "pcap-send", "pcap-file", "pcap-status", "pcap-output", "pcap-findings", "/api/pcap", "Analyzing capture", "No network findings returned.");
  bindUpload("form-nmap", "nmap-send", "nmap-file", "nmap-status", "nmap-output", "nmap-findings", "/api/nmap", "Analyzing scan", "No port findings returned.");
  bindCVEAndPassword();

  $$("[data-export]").forEach((button) => {
    button.addEventListener("click", () => exportReport(button.dataset.export));
  });
}

async function init() {
  bindEvents();
  try {
    const version = await loadVersion();
    if (version.auth_required && !getToken()) {
      showAuth(true, "Enter the configured token to continue.");
      await loadReadiness().then((ready) => {
        $("sidebar-health-dot").className = "dot " + (ready.ok ? "ok" : "bad");
        $("sidebar-health").textContent = ready.ok ? "Service ready" : "Service unavailable";
      });
      return;
    }
    await refreshAll();
  } catch (error) {
    $("sidebar-health-dot").className = "dot bad";
    $("sidebar-health").textContent = "Connection failed";
    toast("Could not reach the dashboard API: " + error.message, "bad");
  }
}

document.addEventListener("DOMContentLoaded", init);
