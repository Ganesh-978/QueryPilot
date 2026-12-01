/**
 * QueryPilot Dashboard — vanilla JS
 *
 * Architecture
 * ------------
 *  State      : single `state` object — single source of truth.
 *  API calls  : async fetch helpers that always return { ok, data, error }.
 *  Render     : pure functions that read state and update the DOM.
 *  Events     : wired once at DOMContentLoaded.
 *
 * No external JS dependencies (Chart.js is loaded via CDN in base.html).
 */

"use strict";

// ──────────────────────────────────────────────────────────────────────────
// State
// ──────────────────────────────────────────────────────────────────────────

const state = {
  method: "offset",        // "offset" | "cursor" | "keyset" | "countless"
  pageSize: 20,
  // OFFSET / countless state
  currentPage: 1,
  totalPages: 1,
  totalCount: 0,
  // Cursor / keyset state
  cursorStack: [],
  currentCursor: null,
  nextCursor: null,
  previousCursor: null,
  hasNext: false,
  hasPrevious: false,
  // Last page data
  results: [],
  sql: "",
  executionTimeMs: 0,
  // Benchmark
  benchmarkChart: null,
};

// ──────────────────────────────────────────────────────────────────────────
// DOM refs
// ──────────────────────────────────────────────────────────────────────────

const $ = (id) => document.getElementById(id);

const els = {
  orderCount:         $("order-count"),
  notification:       $("notification"),
  loadingOverlay:     $("loading-overlay"),
  // Dataset
  datasetSizeSelect:  $("dataset-size-select"),
  clearBeforeGen:     $("clear-before-generate"),
  btnGenerate:        $("btn-generate"),
  btnClear:           $("btn-clear"),
  // Pagination
  btnMethodOffset:    $("btn-method-offset"),
  btnMethodCursor:    $("btn-method-cursor"),
  btnMethodKeyset:    $("btn-method-keyset"),
  btnMethodCountless: $("btn-method-countless"),
  pageSizeSelect:     $("page-size-select"),
  btnFirst:           $("btn-first"),
  btnPrev:            $("btn-prev"),
  btnNext:            $("btn-next"),
  paginationInfo:     $("pagination-info"),
  ordersTbody:        $("orders-tbody"),
  metricTime:         $("metric-time"),
  metricMethod:       $("metric-method"),
  metricCount:        $("metric-count"),
  metricTotal:        $("metric-total"),
  sqlDisplay:         $("sql-display"),
  // Benchmark
  benchDatasetSize:   $("bench-dataset-size"),
  benchPageSize:      $("bench-page-size"),
  benchIterations:    $("bench-iterations"),
  btnBenchmark:       $("btn-benchmark"),
  benchmarkResults:   $("benchmark-results"),
  benchmarkChart:     $("benchmark-chart"),
  limitationsList:    $("limitations-list"),
  benchTableWrapper:  $("benchmark-table-wrapper"),
};

// ──────────────────────────────────────────────────────────────────────────
// Notification helpers
// ──────────────────────────────────────────────────────────────────────────

function showNotification(message, type = "info") {
  els.notification.textContent = message;
  els.notification.className = `notification ${type}`;
  els.notification.classList.remove("hidden");
  clearTimeout(showNotification._timer);
  showNotification._timer = setTimeout(() => {
    els.notification.classList.add("hidden");
  }, 6000);
}

function hideNotification() {
  els.notification.classList.add("hidden");
}

// ──────────────────────────────────────────────────────────────────────────
// Loading state
// ──────────────────────────────────────────────────────────────────────────

let _loadingCount = 0;

function setLoading(on) {
  _loadingCount = Math.max(0, _loadingCount + (on ? 1 : -1));
  if (_loadingCount > 0) {
    els.loadingOverlay.classList.remove("hidden");
  } else {
    els.loadingOverlay.classList.add("hidden");
  }
}

// ──────────────────────────────────────────────────────────────────────────
// Fetch helpers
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

function apiGet(url) {
  return apiFetch(url);
}

function apiPost(url, body) {
  return apiFetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

function apiDelete(url) {
  return apiFetch(url, { method: "DELETE" });
}

function friendlyError(data) {
  if (data && data.detail) return data.detail;
  if (data && data.error) {
    const map = {
      invalid_page: "Invalid page number.",
      invalid_page_size: "Invalid page size.",
      invalid_cursor: "The page cursor is invalid or has expired. Please start from the first page.",
      invalid_direction: "Invalid pagination direction.",
      invalid_ordering: "Unsupported ordering parameter.",
      invalid_count: "Invalid dataset size.",
      dataset_mismatch: `Dataset mismatch: database has ${data.current_count?.toLocaleString()} rows but benchmark requested ${data.requested?.toLocaleString()}. Generate the correct dataset first.`,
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
// Render helpers
// ──────────────────────────────────────────────────────────────────────────

const STATUS_BADGE = {
  pending:    '<span class="badge badge-pending">Pending</span>',
  processing: '<span class="badge badge-processing">Processing</span>',
  completed:  '<span class="badge badge-completed">Completed</span>',
  cancelled:  '<span class="badge badge-cancelled">Cancelled</span>',
};

function renderTable(results, emptyMessage) {
  const msg = emptyMessage || "No records on this page.";
  if (!results || results.length === 0) {
    els.ordersTbody.innerHTML =
      `<tr><td colspan="5" class="empty-state">${msg}</td></tr>`;
    return;
  }
  els.ordersTbody.innerHTML = results.map((o) => `
    <tr>
      <td>${o.id}</td>
      <td>${escapeHtml(o.customer_name)}</td>
      <td>$${Number(o.total_amount).toFixed(2)}</td>
      <td>${STATUS_BADGE[o.status] || escapeHtml(o.status)}</td>
      <td>${new Date(o.created_at).toLocaleString()}</td>
    </tr>
  `).join("");
}

function renderMetrics() {
  els.metricTime.textContent   = state.executionTimeMs
    ? `${state.executionTimeMs.toFixed(3)} ms`
    : "—";
  const methodLabels = { offset: "OFFSET", cursor: "Cursor (ID)", keyset: "Keyset", countless: "Countless" };
  els.metricMethod.textContent = methodLabels[state.method] || state.method;
  els.metricCount.textContent  = state.results.length;
  els.sqlDisplay.textContent   = state.sql || "No query executed yet.";
  if (els.metricTotal) {
    if (state.method === "offset") {
      els.metricTotal.textContent = state.totalCount > 0
        ? `${state.totalCount.toLocaleString()} (page ${state.currentPage}/${state.totalPages})`
        : (state.totalCount === 0 ? "0" : "—");
    } else {
      els.metricTotal.textContent = "N/A (no COUNT)";
    }
  }
}

function renderPaginationNav() {
  const isOffsetLike = state.method === "offset" || state.method === "countless";
  if (isOffsetLike) {
    els.btnPrev.disabled = !state.hasPrevious;
    els.btnNext.disabled = !state.hasNext;
    if (state.method === "offset" && state.totalCount > 0) {
      els.paginationInfo.textContent =
        `Page ${state.currentPage} of ${state.totalPages} — ${state.totalCount.toLocaleString()} total records`;
    } else if (state.method === "countless") {
      els.paginationInfo.textContent = `Page ${state.currentPage}` +
        (state.hasNext ? " (more exist)" : " (last page)");
    } else {
      els.paginationInfo.textContent = "";
    }
  } else {
    els.btnPrev.disabled = !state.hasPrevious;
    els.btnNext.disabled = !state.hasNext;
    els.paginationInfo.textContent = state.results.length > 0
      ? `Showing ${state.results.length} records` : "";
  }
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// ──────────────────────────────────────────────────────────────────────────
// Page fetching — OFFSET
// ──────────────────────────────────────────────────────────────────────────

async function fetchOffsetPage(page) {
  const url = `/api/orders/offset/?page=${page}&page_size=${state.pageSize}`;
  setLoading(true);
  const { ok, data } = await apiGet(url);
  setLoading(false);

  if (!ok) {
    showNotification(friendlyError(data), "error");
    return;
  }

  state.results       = data.results;
  state.currentPage   = data.page;
  state.totalPages    = data.total_pages;
  state.totalCount    = data.total_count;
  state.hasNext       = data.has_next;
  state.hasPrevious   = data.has_previous;
  state.sql           = data.sql;
  state.executionTimeMs = data.execution_time_ms;

  renderTable(state.results);
  renderMetrics();
  renderPaginationNav();
  hideNotification();
}

// ──────────────────────────────────────────────────────────────────────────
// Page fetching — Cursor
// ──────────────────────────────────────────────────────────────────────────

async function fetchCursorPage(cursor, direction) {
  let url = `/api/orders/cursor/?page_size=${state.pageSize}&direction=${direction}`;
  if (cursor) url += `&cursor=${encodeURIComponent(cursor)}`;

  setLoading(true);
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

// ──────────────────────────────────────────────────────────────────────────
// Page fetching — Keyset (querypilot library)
// ──────────────────────────────────────────────────────────────────────────

async function fetchKeysetPage(cursor, direction) {
  let url = `/api/orders/keyset/?page_size=${state.pageSize}&direction=${direction}&ordering=id`;
  if (cursor) url += `&cursor=${encodeURIComponent(cursor)}`;

  setLoading(true);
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

// ──────────────────────────────────────────────────────────────────────────
// Page fetching — Countless (count-free offset)
// ──────────────────────────────────────────────────────────────────────────

async function fetchCountlessPage(page) {
  const url = `/api/orders/countless/?page=${page}&page_size=${state.pageSize}`;
  setLoading(true);
  const { ok, data } = await apiGet(url);
  setLoading(false);

  if (!ok) {
    showNotification(friendlyError(data), "error");
    return;
  }

  state.results       = data.results;
  state.currentPage   = data.page;
  state.hasNext       = data.has_next;
  state.hasPrevious   = data.has_previous;
  state.sql           = data.sql;
  state.executionTimeMs = data.execution_time_ms;
  // No total_count for countless
  state.totalCount    = 0;
  state.totalPages    = 0;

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
    // cursor or keyset
    state.cursorStack   = [];
    state.currentCursor = null;
    state.nextCursor    = null;
    state.previousCursor = null;
    if (state.method === "keyset") {
      await fetchKeysetPage(null, "next");
    } else {
      await fetchCursorPage(null, "next");
    }
  }
}

// ──────────────────────────────────────────────────────────────────────────
// Event handlers
// ──────────────────────────────────────────────────────────────────────────

function onMethodToggle(method) {
  state.method = method;
  els.btnMethodOffset.classList.toggle("active",    method === "offset");
  els.btnMethodCursor.classList.toggle("active",    method === "cursor");
  els.btnMethodKeyset.classList.toggle("active",    method === "keyset");
  els.btnMethodCountless.classList.toggle("active", method === "countless");
  goFirstPage();
}

function onPageSizeChange() {
  state.pageSize = parseInt(els.pageSizeSelect.value, 10);
  goFirstPage();
}

async function onGenerate() {
  const count = parseInt(els.datasetSizeSelect.value, 10);
  const clear  = els.clearBeforeGen.checked;
  setLoading(true);
  const { ok, data } = await apiPost("/api/data/generate/", { count, clear });
  setLoading(false);
  if (!ok) {
    showNotification(friendlyError(data), "error");
    return;
  }
  els.orderCount.textContent = data.total.toLocaleString();
  showNotification(`Created ${data.created.toLocaleString()} orders. Total: ${data.total.toLocaleString()}.`, "success");
  goFirstPage();
}

async function onClear() {
  if (!confirm("Delete all Order records?")) return;
  setLoading(true);
  const { ok, data } = await apiDelete("/api/data/clear/");
  setLoading(false);
  if (!ok) {
    showNotification(friendlyError(data), "error");
    return;
  }
  els.orderCount.textContent = "0";
  showNotification(`Deleted ${data.deleted.toLocaleString()} orders.`, "info");
  state.results         = [];
  state.totalCount      = 0;
  state.hasNext         = false;
  state.hasPrevious     = false;
  state.sql             = "";
  state.executionTimeMs = 0;
  state.currentPage     = 1;
  state.nextCursor      = null;
  state.previousCursor  = null;
  renderTable([], "No data. Use the Dataset section above to generate orders.");
  renderMetrics();
  renderPaginationNav();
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

// ──────────────────────────────────────────────────────────────────────────
// Benchmark
// ──────────────────────────────────────────────────────────────────────────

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

  const pageDefaults = [1, 10, 50, 100].filter((d) => d * pageSize <= datasetSize);
  const pageDepths  = pageDefaults.length > 0 ? pageDefaults : [1];

  setLoading(true);
  const { ok, data } = await apiPost("/api/benchmark/", {
    dataset_size: datasetSize,
    page_size:    pageSize,
    page_depths:  pageDepths,
    iterations,
    methods:      selectedMethods,
  });
  setLoading(false);

  if (!ok) {
    showNotification(friendlyError(data), "error");
    return;
  }

  renderBenchmarkResults(data);
  els.benchmarkResults.classList.remove("hidden");
  hideNotification();
}

function renderBenchmarkResults(data) {
  const { results, limitations } = data;

  // ── Limitations list ────────────────────────────────────────
  els.limitationsList.innerHTML = limitations
    .map((l) => `<li>${escapeHtml(l)}</li>`)
    .join("");

  // ── Chart ───────────────────────────────────────────────────
  const depths  = [...new Set(results.map((r) => r.page_depth))].sort((a, b) => a - b);
  const labels  = depths.map((d) => `Page ${d}`);

  const methodConfig = {
    offset:    { label: "OFFSET (ms)",    bg: "rgba(224,82,82,0.75)",   border: "rgba(224,82,82,1)"   },
    cursor:    { label: "Cursor ID (ms)", bg: "rgba(91,141,239,0.75)",  border: "rgba(91,141,239,1)"  },
    keyset:    { label: "Keyset (ms)",    bg: "rgba(82,199,126,0.75)",  border: "rgba(82,199,126,1)"  },
    countless: { label: "Countless (ms)", bg: "rgba(224,168,74,0.75)",  border: "rgba(224,168,74,1)"  },
  };

  const presentMethods = [...new Set(results.map((r) => r.method))];
  const datasets = presentMethods.map((method) => {
    const cfg = methodConfig[method] || { label: method, bg: "rgba(150,150,150,0.75)", border: "rgba(150,150,150,1)" };
    return {
      label: cfg.label,
      data: depths.map((d) => {
        const r = results.find((r) => r.method === method && r.page_depth === d);
        return r ? r.median_time_ms : null;
      }),
      backgroundColor: cfg.bg,
      borderColor:     cfg.border,
      borderWidth: 1,
      borderRadius: 4,
    };
  });

  if (state.benchmarkChart) {
    state.benchmarkChart.destroy();
    state.benchmarkChart = null;
  }

  const ctx = els.benchmarkChart.getContext("2d");
  state.benchmarkChart = new Chart(ctx, {
    type: "bar",
    data: {
      labels,
      datasets,
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: {
          labels: { color: "#e2e4f0" },
        },
        tooltip: {
          callbacks: {
            label: (ctx) => ` ${ctx.dataset.label}: ${ctx.parsed.y.toFixed(4)} ms`,
          },
        },
      },
      scales: {
        x: {
          ticks: { color: "#8a8fa8" },
          grid:  { color: "#2e3246" },
          title: { display: true, text: "Page Depth", color: "#8a8fa8" },
        },
        y: {
          ticks: { color: "#8a8fa8" },
          grid:  { color: "#2e3246" },
          title: { display: true, text: "Median time (ms)", color: "#8a8fa8" },
          beginAtZero: true,
        },
      },
    },
  });

  // ── Results table ───────────────────────────────────────────
  const methodLabels2 = { offset: "OFFSET", cursor: "Cursor (ID)", keyset: "Keyset", countless: "Countless" };
  const thead = `
    <thead>
      <tr>
        <th>Method</th><th>Page Depth</th><th>Median (ms)</th>
        <th>Min (ms)</th><th>Max (ms)</th>
        <th>Queries</th><th>COUNT(*)</th><th>Records</th>
      </tr>
    </thead>`;
  const tbody = results.map((r) => `
    <tr>
      <td>${methodLabels2[r.method] || r.method}</td>
      <td>${r.page_depth}</td>
      <td><strong>${r.median_time_ms.toFixed(4)}</strong></td>
      <td>${r.min_time_ms.toFixed(4)}</td>
      <td>${r.max_time_ms.toFixed(4)}</td>
      <td>${r.query_count}</td>
      <td>${r.uses_count ? "✓ Yes" : "✗ No"}</td>
      <td>${r.result_count}</td>
    </tr>`).join("");
  els.benchTableWrapper.innerHTML =
    `<div class="table-wrapper"><table>${thead}<tbody>${tbody}</tbody></table></div>`;
}

// ──────────────────────────────────────────────────────────────────────────
// Initialise
// ──────────────────────────────────────────────────────────────────────────

document.addEventListener("DOMContentLoaded", () => {
  // Wire events
  els.btnMethodOffset.addEventListener("click",    () => onMethodToggle("offset"));
  els.btnMethodCursor.addEventListener("click",    () => onMethodToggle("cursor"));
  els.btnMethodKeyset.addEventListener("click",    () => onMethodToggle("keyset"));
  els.btnMethodCountless.addEventListener("click", () => onMethodToggle("countless"));
  els.pageSizeSelect.addEventListener("change", onPageSizeChange);
  els.btnFirst.addEventListener("click",    goFirstPage);
  els.btnPrev.addEventListener("click",     onPrev);
  els.btnNext.addEventListener("click",     onNext);
  els.btnGenerate.addEventListener("click", onGenerate);
  els.btnClear.addEventListener("click",    onClear);
  els.btnBenchmark.addEventListener("click", onRunBenchmark);

  // Load first page if data exists
  const orderCount = parseInt(els.orderCount.textContent.replace(/,/g, ""), 10);
  if (orderCount > 0) {
    goFirstPage();
  }
});
