/**
 * QueryPilot Lab Dashboard — Vanilla JS
 *
 * Manages view navigation, theme switching, live 4-strategy pagination
 * exploration, dataset generation, and Chart.js benchmark visualizations.
 * Preserves all existing backend API contracts.
 */

"use strict";

// ──────────────────────────────────────────────────────────────────────────
// Metadata & State
// ──────────────────────────────────────────────────────────────────────────

const STRATEGY_META = {
  offset:    { label: "OFFSET / LIMIT", countBadge: "Uses COUNT", desc: "Page-number offset with exact count" },
  cursor:    { label: "Cursor (ID)",    countBadge: "No COUNT",   desc: "Legacy ID-only keyset cursor" },
  keyset:    { label: "Keyset",         countBadge: "No COUNT",   desc: "QueryPilot Core multi-column keyset" },
  countless: { label: "Countless",      countBadge: "No COUNT",   desc: "QueryPilot Core offset without COUNT" },
};

const VIEW_TITLES = {
  overview:  "Overview",
  benchmark: "Benchmark Lab",
  docs:      "Documentation",
  about:     "About QueryPilot",
};

const state = {
  activeView: "overview",
  orderCount: 0,
  method: "offset",       // "offset" | "cursor" | "keyset" | "countless"
  keysetOrdering: "id",
  pageSize: 20,
  // OFFSET / countless state
  currentPage: 1,
  totalPages: 1,
  totalCount: 0,
  // Cursor / keyset state
  nextCursor: null,
  previousCursor: null,
  hasNext: false,
  hasPrevious: false,
  // Last page data
  results: [],
  sql: "",
  executionTimeMs: 0,
  // Clear confirmation timer
  clearArmed: false,
  clearTimer: null,
  // Benchmark
  benchmarkChart: null,
  queryChart: null,
  chartType: "bar",
  lastBenchmarkData: null,
};

// ──────────────────────────────────────────────────────────────────────────
// DOM refs
// ──────────────────────────────────────────────────────────────────────────

const $ = (id) => document.getElementById(id);

const els = {
  // Navigation & shell
  sidebar:           $("app-sidebar"),
  sidebarBackdrop:   $("sidebar-backdrop"),
  btnSidebarOpen:    $("btn-sidebar-open"),
  btnSidebarClose:   $("btn-sidebar-close"),
  topbarPageTitle:   $("topbar-page-title"),
  topbarOrderCount:  $("topbar-order-count"),
  topbarBenchPill:   $("topbar-bench-pill"),
  topbarBenchStatus: $("topbar-bench-status"),
  btnThemeToggle:    $("btn-theme-toggle"),
  // Global feedback
  notification:      $("notification"),
  notificationText:  $("notification-text"),
  btnNotifDismiss:   $("btn-notification-dismiss"),
  loadingOverlay:    $("loading-overlay"),
  loadingText:       $("loading-text"),
  // Overview KPIs
  orderCount:        $("order-count"),
  kpiStrategyBadge:  $("kpi-strategy-count-badge"),
  kpiStrategyName:   $("kpi-strategy-name"),
  kpiStrategyDesc:   $("kpi-strategy-desc"),
  kpiLastLatency:    $("kpi-last-latency"),
  kpiLastRecords:    $("kpi-last-records"),
  kpiBenchStatus:    $("kpi-bench-status"),
  kpiBenchTag:       $("kpi-bench-tag"),
  kpiBenchSub:       $("kpi-bench-sub"),
  // Dataset
  datasetSizeSelect: $("dataset-size-select"),
  clearBeforeGen:    $("clear-before-generate"),
  btnGenerate:       $("btn-generate"),
  btnClear:          $("btn-clear"),
  // Pagination Explorer
  btnMethodOffset:   $("btn-method-offset"),
  btnMethodCursor:   $("btn-method-cursor"),
  btnMethodKeyset:   $("btn-method-keyset"),
  btnMethodCountless:$("btn-method-countless"),
  keysetOrderGroup:  $("keyset-ordering-group"),
  keysetOrderSelect: $("keyset-ordering-select"),
  pageSizeSelect:    $("page-size-select"),
  btnFirst:          $("btn-first"),
  btnPrev:           $("btn-prev"),
  btnNext:           $("btn-next"),
  paginationInfo:    $("pagination-info"),
  ordersTbody:       $("orders-tbody"),
  metricTime:        $("metric-time"),
  metricMethod:      $("metric-method"),
  metricCount:       $("metric-count"),
  metricTotal:       $("metric-total"),
  sqlDisplay:        $("sql-display"),
  btnCopySql:        $("btn-copy-sql"),
  // Benchmark Lab
  benchDatasetSize:  $("bench-dataset-size"),
  benchPageSize:     $("bench-page-size"),
  benchIterations:   $("bench-iterations"),
  benchMismatchHint: $("bench-mismatch-hint"),
  btnBenchmark:      $("btn-benchmark"),
  benchmarkEmpty:    $("benchmark-empty"),
  benchmarkResults:  $("benchmark-results"),
  benchmarkChart:    $("benchmark-chart"),
  benchmarkQChart:   $("benchmark-query-chart"),
  btnChartBar:       $("btn-chart-bar"),
  btnChartLine:      $("btn-chart-line"),
  benchStatEntries:  $("bench-stat-entries"),
  benchStatFastest:  $("bench-stat-fastest"),
  benchStatFastTime: $("bench-stat-fastest-time"),
  benchStatCountUsr: $("bench-stat-count-users"),
  benchStatQCount:   $("bench-stat-qcount"),
  benchTableWrapper: $("benchmark-table-wrapper"),
  limitationsList:   $("limitations-list"),
};

// ──────────────────────────────────────────────────────────────────────────
// Navigation & Theme
// ──────────────────────────────────────────────────────────────────────────

function openMobileSidebar() {
  els.sidebar.classList.add("is-open");
  els.sidebarBackdrop.classList.remove("hidden");
  els.btnSidebarOpen.setAttribute("aria-expanded", "true");
}

function closeMobileSidebar() {
  els.sidebar.classList.remove("is-open");
  els.sidebarBackdrop.classList.add("hidden");
  els.btnSidebarOpen.setAttribute("aria-expanded", "false");
}

function setActiveView(viewName, updateHash = true) {
  if (!VIEW_TITLES[viewName]) viewName = "overview";
  state.activeView = viewName;

  document.querySelectorAll(".view-section").forEach((sec) => {
    const isTarget = sec.id === `view-${viewName}`;
    sec.classList.toggle("active", isTarget);
    sec.hidden = !isTarget;
  });

  document.querySelectorAll(".nav-item[data-nav]").forEach((btn) => {
    const active = btn.dataset.nav === viewName;
    btn.classList.toggle("active", active);
    if (active) {
      btn.setAttribute("aria-current", "page");
    } else {
      btn.removeAttribute("aria-current");
    }
  });

  els.topbarPageTitle.textContent = VIEW_TITLES[viewName];

  if (updateHash && window.location.hash !== `#${viewName}`) {
    history.replaceState(null, "", `#${viewName}`);
  }

  closeMobileSidebar();
  window.scrollTo(0, 0);

  if (viewName === "benchmark") {
    updateBenchmarkHints();
    if (state.lastBenchmarkData) {
      renderCharts(state.lastBenchmarkData);
    }
  }
}

function toggleTheme() {
  const current = document.documentElement.getAttribute("data-theme") || "dark";
  const next = current === "dark" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", next);
  try {
    localStorage.setItem("qp-theme", next);
  } catch (e) {}

  if (state.lastBenchmarkData) {
    renderCharts(state.lastBenchmarkData);
  }
}

function cssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

// ──────────────────────────────────────────────────────────────────────────
// Notifications & Loading
// ──────────────────────────────────────────────────────────────────────────

function showNotification(message, type = "info") {
  els.notificationText.textContent = message;
  els.notification.className = `notification ${type}`;
  els.notification.classList.remove("hidden");
  clearTimeout(showNotification._timer);
  showNotification._timer = setTimeout(hideNotification, 7000);
}

function hideNotification() {
  els.notification.classList.add("hidden");
}

let _loadingCount = 0;

function setLoading(on, label = "Running query…") {
  _loadingCount = Math.max(0, _loadingCount + (on ? 1 : -1));
  if (_loadingCount > 0) {
    els.loadingText.textContent = label;
    els.loadingOverlay.classList.remove("hidden");
  } else {
    els.loadingOverlay.classList.add("hidden");
  }
}

// ──────────────────────────────────────────────────────────────────────────
// Fetch Helpers
// ──────────────────────────────────────────────────────────────────────────

async function apiFetch(url, options = {}) {
  try {
    const res = await fetch(url, options);
    let data;
    try {
      data = await res.json();
    } catch {
      data = { error: "non_json_response", detail: `HTTP ${res.status}` };
    }
    return { ok: res.ok, status: res.status, data };
  } catch (err) {
    return { ok: false, status: 0, data: { error: "network_error", detail: err.message } };
  }
}

const apiGet    = (url) => apiFetch(url);
const apiDelete = (url) => apiFetch(url, { method: "DELETE" });
const apiPost   = (url, body) => apiFetch(url, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

function friendlyError(data) {
  if (data && data.error === "dataset_mismatch") {
    return `Dataset mismatch: database currently has ${data.current_count?.toLocaleString()} rows, but benchmark requested ${data.requested?.toLocaleString()}. Generate the matching dataset in Overview or adjust Dataset size.`;
  }
  if (data && data.detail) return data.detail;
  if (data && data.error) {
    const map = {
      invalid_page: "Invalid page number.",
      invalid_page_size: "Invalid page size.",
      invalid_page_depths: "Invalid page depths selection.",
      invalid_cursor: "The page cursor is invalid or has expired. Please return to the first page.",
      invalid_direction: "Invalid pagination direction.",
      invalid_ordering: "Unsupported ordering parameter.",
      invalid_count: "Invalid dataset size.",
      invalid_iterations: "Invalid iteration count.",
      invalid_methods: "Invalid benchmark strategy selection.",
      internal_error: "A server error occurred. Check the Django console.",
      network_error: `Network error: ${data.detail}`,
    };
    return map[data.error] || `Error: ${data.error}`;
  }
  return "An unexpected error occurred.";
}

// ──────────────────────────────────────────────────────────────────────────
// Shared Render Helpers
// ──────────────────────────────────────────────────────────────────────────

const STATUS_BADGE = {
  pending:    '<span class="badge badge-pending">Pending</span>',
  processing: '<span class="badge badge-processing">Processing</span>',
  completed:  '<span class="badge badge-completed">Completed</span>',
  cancelled:  '<span class="badge badge-cancelled">Cancelled</span>',
};

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function updateOrderCountDisplay(count) {
  state.orderCount = count;
  const formatted = count.toLocaleString();
  els.orderCount.textContent = formatted;
  els.topbarOrderCount.textContent = formatted;
  updateBenchmarkHints();
}

function setBenchmarkStatus(status, tagText, subText, pillClass) {
  els.kpiBenchStatus.textContent = status;
  els.kpiBenchTag.textContent = tagText;
  els.kpiBenchSub.textContent = subText;
  els.topbarBenchStatus.textContent = status;
  els.topbarBenchPill.className = `status-pill ${pillClass || "status-pill-muted"}`;
}

function renderStrategyKPI() {
  const meta = STRATEGY_META[state.method] || STRATEGY_META.offset;
  els.kpiStrategyName.textContent = meta.label;
  els.kpiStrategyBadge.textContent = meta.countBadge;
  els.kpiStrategyDesc.textContent = meta.desc;
  els.keysetOrderGroup.hidden = state.method !== "keyset";
}

function formatCurrency(value) {
  if (value === null || value === undefined || value === "") return "—";
  const amount = Number(value);
  if (!Number.isFinite(amount)) return "—";
  return `$${amount.toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function renderTable(results, emptyMessage) {
  const msg = emptyMessage || "No records on this page.";
  if (!results || results.length === 0) {
    els.ordersTbody.innerHTML =
      `<tr><td colspan="5" class="empty-state">${escapeHtml(msg)}</td></tr>`;
    return;
  }
  els.ordersTbody.innerHTML = results.map((o) => `
    <tr>
      <td class="tabular-nums"><code>${o.id}</code></td>
      <td>${escapeHtml(o.customer_name)}</td>
      <td class="tabular-nums">${escapeHtml(formatCurrency(o.total_amount))}</td>
      <td>${STATUS_BADGE[o.status] || escapeHtml(o.status)}</td>
      <td class="tabular-nums">${escapeHtml(new Date(o.created_at).toLocaleString())}</td>
    </tr>
  `).join("");
}

function renderMetrics() {
  const hasTime = typeof state.executionTimeMs === "number" && state.executionTimeMs > 0;
  const formattedTime = hasTime ? `${state.executionTimeMs.toFixed(3)} ms` : "—";

  els.metricTime.textContent = formattedTime;
  els.kpiLastLatency.textContent = formattedTime;
  els.kpiLastRecords.textContent = state.results.length > 0
    ? `${state.results.length} rows via ${STRATEGY_META[state.method].label}`
    : (state.orderCount === 0 ? "Dataset is empty" : "No rows on page");

  els.metricMethod.textContent = STRATEGY_META[state.method]?.label || state.method;
  els.metricCount.textContent = state.results.length;
  els.sqlDisplay.textContent = state.sql || "No query executed yet.";

  if (state.method === "offset") {
    els.metricTotal.textContent = state.totalCount > 0
      ? `${state.totalCount.toLocaleString()} (page ${state.currentPage}/${state.totalPages})`
      : (state.totalCount === 0 ? "0" : "—");
  } else {
    els.metricTotal.textContent = "N/A (no COUNT)";
  }
}

function renderPaginationNav() {
  els.btnPrev.disabled = !state.hasPrevious;
  els.btnNext.disabled = !state.hasNext;

  if (state.method === "offset") {
    els.paginationInfo.textContent = state.totalCount > 0
      ? `Page ${state.currentPage} of ${state.totalPages} — ${state.totalCount.toLocaleString()} total rows`
      : "0 rows";
  } else if (state.method === "countless") {
    els.paginationInfo.textContent = state.results.length > 0
      ? `Page ${state.currentPage}${state.hasNext ? " (more pages available)" : " (last page)"}`
      : `Page ${state.currentPage} (empty)`;
  } else {
    els.paginationInfo.textContent = state.results.length > 0
      ? `Showing ${state.results.length} rows${state.method === "keyset" ? ` · ordering: ${state.keysetOrdering}` : ""}`
      : "No rows on this page";
  }
}

// ──────────────────────────────────────────────────────────────────────────
// Explorer Page Fetching
// ──────────────────────────────────────────────────────────────────────────

async function fetchOffsetPage(page) {
  setLoading(true, "Fetching OFFSET page…");
  const { ok, data } = await apiGet(`/api/orders/offset/?page=${page}&page_size=${state.pageSize}`);
  setLoading(false);
  if (!ok) {
    showNotification(friendlyError(data), "error");
    return;
  }

  state.results         = data.results;
  state.currentPage     = data.page;
  state.totalPages      = data.total_pages;
  state.totalCount      = data.total_count;
  state.hasNext         = data.has_next;
  state.hasPrevious     = data.has_previous;
  state.sql             = data.sql;
  state.executionTimeMs = data.execution_time_ms;

  renderTable(state.results);
  renderMetrics();
  renderPaginationNav();
  hideNotification();
}

async function fetchCursorPage(cursor, direction) {
  let url = `/api/orders/cursor/?page_size=${state.pageSize}&direction=${direction}`;
  if (cursor) url += `&cursor=${encodeURIComponent(cursor)}`;

  setLoading(true, "Fetching Cursor page…");
  const { ok, data } = await apiGet(url);
  setLoading(false);
  if (!ok) {
    showNotification(friendlyError(data), "error");
    return;
  }

  state.results         = data.results;
  state.nextCursor      = data.next_cursor;
  state.previousCursor  = data.previous_cursor;
  state.hasNext         = data.has_next;
  state.hasPrevious     = data.has_previous;
  state.sql             = data.sql;
  state.executionTimeMs = data.execution_time_ms;

  renderTable(state.results);
  renderMetrics();
  renderPaginationNav();
  hideNotification();
}

async function fetchKeysetPage(cursor, direction) {
  let url = `/api/orders/keyset/?page_size=${state.pageSize}&direction=${direction}&ordering=${encodeURIComponent(state.keysetOrdering)}`;
  if (cursor) url += `&cursor=${encodeURIComponent(cursor)}`;

  setLoading(true, "Fetching Keyset page…");
  const { ok, data } = await apiGet(url);
  setLoading(false);
  if (!ok) {
    showNotification(friendlyError(data), "error");
    return;
  }

  state.results         = data.results;
  state.nextCursor      = data.next_cursor;
  state.previousCursor  = data.previous_cursor;
  state.hasNext         = data.has_next;
  state.hasPrevious     = data.has_previous;
  state.sql             = data.sql;
  state.executionTimeMs = data.execution_time_ms;

  renderTable(state.results);
  renderMetrics();
  renderPaginationNav();
  hideNotification();
}

async function fetchCountlessPage(page) {
  setLoading(true, "Fetching Countless page…");
  const { ok, data } = await apiGet(`/api/orders/countless/?page=${page}&page_size=${state.pageSize}`);
  setLoading(false);
  if (!ok) {
    showNotification(friendlyError(data), "error");
    return;
  }

  state.results         = data.results;
  state.currentPage     = data.page;
  state.hasNext         = data.has_next;
  state.hasPrevious     = data.has_previous;
  state.sql             = data.sql;
  state.executionTimeMs = data.execution_time_ms;
  state.totalCount      = 0;
  state.totalPages      = 0;

  renderTable(state.results);
  renderMetrics();
  renderPaginationNav();
  hideNotification();
}

async function goFirstPage() {
  if (state.method === "offset") {
    state.currentPage = 1;
    await fetchOffsetPage(1);
  } else if (state.method === "countless") {
    state.currentPage = 1;
    await fetchCountlessPage(1);
  } else {
    state.nextCursor     = null;
    state.previousCursor = null;
    if (state.method === "keyset") {
      await fetchKeysetPage(null, "next");
    } else {
      await fetchCursorPage(null, "next");
    }
  }
}

// ──────────────────────────────────────────────────────────────────────────
// Explorer & Dataset Handlers
// ──────────────────────────────────────────────────────────────────────────

function onMethodToggle(method) {
  state.method = method;
  const map = {
    offset:    els.btnMethodOffset,
    cursor:    els.btnMethodCursor,
    keyset:    els.btnMethodKeyset,
    countless: els.btnMethodCountless,
  };
  Object.entries(map).forEach(([key, btn]) => {
    const active = key === method;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", active ? "true" : "false");
  });
  renderStrategyKPI();
  goFirstPage();
}

function onPageSizeChange() {
  state.pageSize = parseInt(els.pageSizeSelect.value, 10);
  goFirstPage();
}

function onKeysetOrderingChange() {
  state.keysetOrdering = els.keysetOrderSelect.value;
  if (state.method === "keyset") {
    goFirstPage();
  }
}

async function onGenerate() {
  const count = parseInt(els.datasetSizeSelect.value, 10);
  const clear = els.clearBeforeGen.checked;
  setLoading(true, `Generating ${count.toLocaleString()} Order rows…`);
  const { ok, data } = await apiPost("/api/data/generate/", { count, clear });
  setLoading(false);
  if (!ok) {
    showNotification(friendlyError(data), "error");
    return;
  }
  updateOrderCountDisplay(data.total);
  if (["1000", "10000", "50000"].includes(String(data.total))) {
    els.benchDatasetSize.value = String(data.total);
    updateBenchmarkHints();
  }
  showNotification(`Generated ${data.created.toLocaleString()} orders. Total rows: ${data.total.toLocaleString()}.`, "success");
  await goFirstPage();
}

function disarmClearButton() {
  state.clearArmed = false;
  clearTimeout(state.clearTimer);
  els.btnClear.textContent = "Clear All";
  els.btnClear.classList.remove("btn-danger-solid");
  els.btnClear.classList.add("btn-danger-ghost");
}

async function onClear() {
  if (!state.clearArmed) {
    state.clearArmed = true;
    els.btnClear.textContent = "Confirm Clear?";
    els.btnClear.classList.remove("btn-danger-ghost");
    els.btnClear.classList.add("btn-danger-solid");
    state.clearTimer = setTimeout(disarmClearButton, 4500);
    return;
  }

  disarmClearButton();
  setLoading(true, "Clearing dataset…");
  const { ok, data } = await apiDelete("/api/data/clear/");
  setLoading(false);
  if (!ok) {
    showNotification(friendlyError(data), "error");
    return;
  }

  updateOrderCountDisplay(0);
  state.results         = [];
  state.totalCount      = 0;
  state.hasNext         = false;
  state.hasPrevious     = false;
  state.sql             = "";
  state.executionTimeMs = 0;
  state.currentPage     = 1;
  state.nextCursor      = null;
  state.previousCursor  = null;

  renderTable([], "No data in database. Use the Dataset Generator above to create sample orders.");
  renderMetrics();
  renderPaginationNav();
  showNotification(`Deleted ${data.deleted.toLocaleString()} Order rows.`, "info");
}

async function onPrev() {
  if (state.method === "offset") {
    if (state.currentPage > 1) await fetchOffsetPage(state.currentPage - 1);
  } else if (state.method === "countless") {
    if (state.currentPage > 1) await fetchCountlessPage(state.currentPage - 1);
  } else if (state.method === "keyset") {
    if (state.previousCursor) await fetchKeysetPage(state.previousCursor, "prev");
  } else {
    if (state.previousCursor) await fetchCursorPage(state.previousCursor, "prev");
  }
}

async function onNext() {
  if (state.method === "offset") {
    await fetchOffsetPage(state.currentPage + 1);
  } else if (state.method === "countless") {
    await fetchCountlessPage(state.currentPage + 1);
  } else if (state.method === "keyset") {
    if (state.nextCursor) await fetchKeysetPage(state.nextCursor, "next");
  } else {
    if (state.nextCursor) await fetchCursorPage(state.nextCursor, "next");
  }
}

async function onCopySql() {
  const sql = els.sqlDisplay.textContent;
  if (!sql || sql === "No query executed yet.") return;
  try {
    await navigator.clipboard.writeText(sql);
    els.btnCopySql.textContent = "Copied";
    setTimeout(() => { els.btnCopySql.textContent = "Copy SQL"; }, 1800);
  } catch {
    showNotification("Unable to copy SQL to clipboard in this browser context.", "info");
  }
}

// ──────────────────────────────────────────────────────────────────────────
// Benchmark Controls, Execution & Visualization
// ──────────────────────────────────────────────────────────────────────────

function updateBenchmarkHints() {
  const datasetSize = parseInt(els.benchDatasetSize.value, 10);
  const pageSize    = parseInt(els.benchPageSize.value, 10);
  const maxPages    = Math.max(1, Math.floor(datasetSize / pageSize));

  document.querySelectorAll('input[name="bench-depth"]').forEach((cb) => {
    const depth = parseInt(cb.value, 10);
    const valid = depth <= maxPages;
    cb.disabled = !valid;
    if (!valid) cb.checked = false;
  });

  // Ensure at least Page 1 stays checked when all previously checked depths were disabled
  const anyChecked = document.querySelectorAll('input[name="bench-depth"]:checked').length > 0;
  if (!anyChecked) {
    const page1 = document.querySelector('input[name="bench-depth"][value="1"]');
    if (page1) page1.checked = true;
  }

  if (state.orderCount !== datasetSize) {
    els.benchMismatchHint.textContent =
      `Database currently contains ${state.orderCount.toLocaleString()} rows, while benchmark target is ${datasetSize.toLocaleString()}. Generate ${datasetSize.toLocaleString()} rows or change Dataset size to avoid a 409 mismatch.`;
    els.benchMismatchHint.classList.remove("hidden");
  } else {
    els.benchMismatchHint.classList.add("hidden");
  }
}

async function onRunBenchmark() {
  const datasetSize = parseInt(els.benchDatasetSize.value, 10);
  const pageSize    = parseInt(els.benchPageSize.value, 10);
  const iterations  = parseInt(els.benchIterations.value, 10);

  const selectedMethods = Array.from(
    document.querySelectorAll('input[name="bench-method"]:checked')
  ).map((el) => el.value);

  if (selectedMethods.length === 0) {
    showNotification("Select at least one pagination strategy to benchmark.", "error");
    return;
  }

  const selectedDepths = Array.from(
    document.querySelectorAll('input[name="bench-depth"]:checked')
  ).map((el) => parseInt(el.value, 10)).sort((a, b) => a - b);

  if (selectedDepths.length === 0) {
    showNotification("Select at least one page depth to benchmark.", "error");
    return;
  }

  setBenchmarkStatus("Running", "Active", `${selectedMethods.length} strategies × ${selectedDepths.length} depths`, "is-running");
  els.btnBenchmark.disabled = true;
  setLoading(true, "Running warm-up and timed benchmark iterations…");

  const { ok, data } = await apiPost("/api/benchmark/", {
    dataset_size: datasetSize,
    page_size:    pageSize,
    page_depths:  selectedDepths,
    iterations,
    methods:      selectedMethods,
  });

  setLoading(false);
  els.btnBenchmark.disabled = false;

  if (!ok) {
    setBenchmarkStatus("Error", "Failed", friendlyError(data), "is-error");
    showNotification(friendlyError(data), "error");
    return;
  }

  state.lastBenchmarkData = data;
  renderBenchmarkResults(data);
  els.benchmarkEmpty.classList.add("hidden");
  els.benchmarkResults.classList.remove("hidden");
  setBenchmarkStatus("Complete", "Measured", `${data.results.length} entries recorded`, "is-complete");
  hideNotification();
}

function renderBenchmarkSummary(results) {
  els.benchStatEntries.textContent = results.length;

  const maxDepth = Math.max(...results.map((r) => r.page_depth));
  const atMax = results.filter((r) => r.page_depth === maxDepth);
  atMax.sort((a, b) => a.median_time_ms - b.median_time_ms);
  if (atMax.length > 0) {
    const best = atMax[0];
    els.benchStatFastest.textContent = STRATEGY_META[best.method]?.label || best.method;
    els.benchStatFastTime.textContent = `${best.median_time_ms.toFixed(4)} ms @ Page ${maxDepth}`;
  }

  const countUsers = new Set(results.filter((r) => r.uses_count).map((r) => r.method));
  const totalMethods = new Set(results.map((r) => r.method));
  els.benchStatCountUsr.textContent = `${countUsers.size} / ${totalMethods.size}`;

  const qCounts = results.map((r) => r.query_count);
  const minQ = Math.min(...qCounts);
  const maxQ = Math.max(...qCounts);
  els.benchStatQCount.textContent = minQ === maxQ ? `${minQ}` : `${minQ} – ${maxQ}`;
}

function renderCharts(data) {
  if (typeof Chart === "undefined") return;
  const { results } = data;
  if (!results || results.length === 0) return;

  const depths = [...new Set(results.map((r) => r.page_depth))].sort((a, b) => a - b);
  const labels = depths.map((d) => `Page ${d}`);

  const methodStyle = {
    offset:    { label: "OFFSET / LIMIT", bg: "rgba(239, 68, 68, 0.78)",  border: "#ef4444" },
    cursor:    { label: "Cursor (ID)",    bg: "rgba(59, 130, 246, 0.78)", border: "#3b82f6" },
    keyset:    { label: "Keyset",         bg: "rgba(16, 185, 129, 0.78)", border: "#10b981" },
    countless: { label: "Countless",      bg: "rgba(245, 158, 11, 0.78)", border: "#f59e0b" },
  };

  const gridColor = cssVar("--chart-grid") || "rgba(255,255,255,0.08)";
  const tickColor = cssVar("--chart-tick") || "#a1a1aa";
  const legendColor = cssVar("--chart-legend") || "#e4e4e7";

  const presentMethods = [...new Set(results.map((r) => r.method))];
  const isLine = state.chartType === "line";

  const datasets = presentMethods.map((method) => {
    const cfg = methodStyle[method] || { label: method, bg: "rgba(148,163,184,0.7)", border: "#94a3b8" };
    return {
      label: cfg.label,
      data: depths.map((d) => {
        const entry = results.find((r) => r.method === method && r.page_depth === d);
        return entry ? entry.median_time_ms : null;
      }),
      backgroundColor: isLine ? cfg.border : cfg.bg,
      borderColor: cfg.border,
      borderWidth: isLine ? 2 : 1,
      borderRadius: isLine ? 0 : 4,
      tension: 0.2,
      pointRadius: isLine ? 4 : 0,
    };
  });

  if (state.benchmarkChart) {
    state.benchmarkChart.destroy();
    state.benchmarkChart = null;
  }

  state.benchmarkChart = new Chart(els.benchmarkChart.getContext("2d"), {
    type: state.chartType,
    data: { labels, datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { labels: { color: legendColor, boxWidth: 12 } },
        tooltip: {
          callbacks: {
            label: (ctx) => {
              const method = presentMethods[ctx.datasetIndex];
              const depth = depths[ctx.dataIndex];
              const row = results.find((r) => r.method === method && r.page_depth === depth);
              if (!row) return ` ${ctx.dataset.label}: N/A`;
              return ` ${ctx.dataset.label}: ${row.median_time_ms.toFixed(4)} ms (min ${row.min_time_ms.toFixed(4)}, max ${row.max_time_ms.toFixed(4)})`;
            },
          },
        },
      },
      scales: {
        x: {
          ticks: { color: tickColor },
          grid: { color: gridColor },
          title: { display: true, text: "Page Depth", color: tickColor },
        },
        y: {
          ticks: { color: tickColor },
          grid: { color: gridColor },
          title: { display: true, text: "Median Execution Time (ms)", color: tickColor },
          beginAtZero: true,
        },
      },
    },
  });

  // Chart 2: SQL Query Count by Strategy
  if (state.queryChart) {
    state.queryChart.destroy();
    state.queryChart = null;
  }

  const queryLabels = presentMethods.map((m) => methodStyle[m]?.label || m);
  const queryCounts = presentMethods.map((m) => {
    const entry = results.find((r) => r.method === m);
    return entry ? entry.query_count : 0;
  });
  const queryColors = presentMethods.map((m) => methodStyle[m]?.bg || "rgba(148,163,184,0.7)");
  const queryBorders = presentMethods.map((m) => methodStyle[m]?.border || "#94a3b8");

  state.queryChart = new Chart(els.benchmarkQChart.getContext("2d"), {
    type: "bar",
    data: {
      labels: queryLabels,
      datasets: [{
        label: "SQL queries per fetch",
        data: queryCounts,
        backgroundColor: queryColors,
        borderColor: queryBorders,
        borderWidth: 1,
        borderRadius: 4,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            label: (ctx) => {
              const method = presentMethods[ctx.dataIndex];
              const entry = results.find((r) => r.method === method);
              const countLabel = entry && entry.uses_count ? "includes COUNT(*)" : "count-free";
              return ` ${ctx.parsed.y} query(s) (${countLabel})`;
            },
          },
        },
      },
      scales: {
        x: {
          ticks: { color: tickColor },
          grid: { display: false },
        },
        y: {
          ticks: { color: tickColor, stepSize: 1 },
          grid: { color: gridColor },
          title: { display: true, text: "SQL Queries", color: tickColor },
          beginAtZero: true,
          suggestedMax: 3,
        },
      },
    },
  });
}

function renderBenchmarkTable(results) {
  const bestByDepth = {};
  results.forEach((r) => {
    if (bestByDepth[r.page_depth] === undefined || r.median_time_ms < bestByDepth[r.page_depth]) {
      bestByDepth[r.page_depth] = r.median_time_ms;
    }
  });

  const thead = `
    <thead>
      <tr>
        <th>Strategy</th>
        <th>Page Depth</th>
        <th>Median (ms)</th>
        <th>Min (ms)</th>
        <th>Max (ms)</th>
        <th>Queries</th>
        <th>COUNT(*)</th>
        <th>Records</th>
      </tr>
    </thead>`;

  const tbody = results.map((r) => {
    const label = STRATEGY_META[r.method]?.label || r.method;
    const isBest = r.median_time_ms === bestByDepth[r.page_depth];
    return `
      <tr>
        <td>
          <span class="strategy-dot strategy-dot-${escapeHtml(r.method)}" aria-hidden="true"></span>
          <strong style="margin-left: 0.4rem;">${escapeHtml(label)}</strong>
        </td>
        <td class="tabular-nums">${r.page_depth}</td>
        <td class="tabular-nums">
          <strong>${r.median_time_ms.toFixed(4)}</strong>
          ${isBest ? '<span class="badge-best">Fastest</span>' : ""}
        </td>
        <td class="tabular-nums">${r.min_time_ms.toFixed(4)}</td>
        <td class="tabular-nums">${r.max_time_ms.toFixed(4)}</td>
        <td class="tabular-nums">${r.query_count}</td>
        <td>${r.uses_count
          ? '<span class="badge badge-pending">Yes</span>'
          : '<span class="badge badge-completed">No</span>'}</td>
        <td class="tabular-nums">${r.result_count}</td>
      </tr>`;
  }).join("");

  els.benchTableWrapper.innerHTML =
    `<div class="table-wrapper"><table>${thead}<tbody>${tbody}</tbody></table></div>`;
}

function renderBenchmarkResults(data) {
  const { results, limitations } = data;
  els.limitationsList.innerHTML = (limitations || [])
    .map((l) => `<li>${escapeHtml(l)}</li>`)
    .join("");
  renderBenchmarkSummary(results);
  renderCharts(data);
  renderBenchmarkTable(results);
}

function setChartType(chartType) {
  state.chartType = chartType;
  els.btnChartBar.classList.toggle("active", chartType === "bar");
  els.btnChartLine.classList.toggle("active", chartType === "line");
  if (state.lastBenchmarkData) {
    renderCharts(state.lastBenchmarkData);
  }
}

// ──────────────────────────────────────────────────────────────────────────
// Initialise
// ──────────────────────────────────────────────────────────────────────────

document.addEventListener("DOMContentLoaded", () => {
  // Navigation & shell
  document.querySelectorAll("[data-nav]").forEach((el) => {
    el.addEventListener("click", (e) => {
      if (el.tagName === "A") e.preventDefault();
      setActiveView(el.dataset.nav);
    });
  });

  els.btnSidebarOpen.addEventListener("click", openMobileSidebar);
  els.btnSidebarClose.addEventListener("click", closeMobileSidebar);
  els.sidebarBackdrop.addEventListener("click", closeMobileSidebar);
  els.btnThemeToggle.addEventListener("click", toggleTheme);
  els.btnNotifDismiss.addEventListener("click", hideNotification);

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeMobileSidebar();
  });

  // Explorer events
  els.btnMethodOffset.addEventListener("click",    () => onMethodToggle("offset"));
  els.btnMethodCursor.addEventListener("click",    () => onMethodToggle("cursor"));
  els.btnMethodKeyset.addEventListener("click",    () => onMethodToggle("keyset"));
  els.btnMethodCountless.addEventListener("click", () => onMethodToggle("countless"));
  els.keysetOrderSelect.addEventListener("change", onKeysetOrderingChange);
  els.pageSizeSelect.addEventListener("change",    onPageSizeChange);
  els.btnFirst.addEventListener("click",           goFirstPage);
  els.btnPrev.addEventListener("click",            onPrev);
  els.btnNext.addEventListener("click",            onNext);
  els.btnGenerate.addEventListener("click",        onGenerate);
  els.btnClear.addEventListener("click",           onClear);
  els.btnCopySql.addEventListener("click",         onCopySql);

  // Benchmark events
  els.benchDatasetSize.addEventListener("change",  updateBenchmarkHints);
  els.benchPageSize.addEventListener("change",     updateBenchmarkHints);
  els.btnBenchmark.addEventListener("click",       onRunBenchmark);
  els.btnChartBar.addEventListener("click",        () => setChartType("bar"));
  els.btnChartLine.addEventListener("click",       () => setChartType("line"));

  // Sync initial dataset count
  const initialCount = parseInt(els.orderCount.textContent.replace(/,/g, ""), 10) || 0;
  updateOrderCountDisplay(initialCount);
  if (["1000", "10000", "50000"].includes(String(initialCount))) {
    els.benchDatasetSize.value = String(initialCount);
  }
  renderStrategyKPI();
  updateBenchmarkHints();

  // Restore hash route if present
  const hashView = window.location.hash.replace("#", "");
  if (VIEW_TITLES[hashView]) {
    setActiveView(hashView, false);
  }

  // Load first page if data exists
  if (initialCount > 0) {
    goFirstPage();
  }
});
