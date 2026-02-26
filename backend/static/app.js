/* ═══════════════════════════════════════════════════════════════════════
   ViajeHub Settlement Reconciliation — Frontend App
   ═══════════════════════════════════════════════════════════════════════ */

"use strict";

// ── State ─────────────────────────────────────────────────────────────────
const state = {
  report:          null,
  filteredRows:    [],
  page:            1,
  pageSize:        20,
  statusFilter:    "all",
  processorFilter: "all",
  countryFilter:   "all",
  searchQuery:     "",
  sortKey:         "amount_usd_desc",
  charts:          {},
};

// ── DOM helpers ───────────────────────────────────────────────────────────
const $  = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);

function show(el) { el.classList.remove("hidden"); }
function hide(el) { el.classList.add("hidden"); }

function fmtUSD(v) {
  if (v == null) return "—";
  return new Intl.NumberFormat("en-US", {
    style: "currency", currency: "USD", minimumFractionDigits: 2,
  }).format(v);
}

function fmtNum(v, decimals = 2) {
  if (v == null) return "—";
  return Number(v).toLocaleString("en-US", { minimumFractionDigits: decimals });
}

function fmtDate(s) {
  if (!s) return "—";
  return s.slice(0, 10);
}

// ── File upload setup ─────────────────────────────────────────────────────
function setupDrop(dropId, inputId, nameId) {
  const drop  = document.getElementById(dropId);
  const input = document.getElementById(inputId);
  const name  = document.getElementById(nameId);

  drop.addEventListener("click", () => input.click());

  input.addEventListener("change", () => {
    if (input.files[0]) {
      name.textContent = input.files[0].name;
      drop.classList.add("has-file");
    }
    checkBothFiles();
  });

  drop.addEventListener("dragover", (e) => {
    e.preventDefault(); drop.classList.add("drag-over");
  });
  drop.addEventListener("dragleave", () => drop.classList.remove("drag-over"));
  drop.addEventListener("drop", (e) => {
    e.preventDefault(); drop.classList.remove("drag-over");
    const file = e.dataTransfer.files[0];
    if (file && file.name.endsWith(".csv")) {
      const dt = new DataTransfer();
      dt.items.add(file);
      input.files = dt.files;
      name.textContent = file.name;
      drop.classList.add("has-file");
      checkBothFiles();
    }
  });
}

function checkBothFiles() {
  const txn  = document.getElementById("txnInput").files[0];
  const sett = document.getElementById("settInput").files[0];
  document.getElementById("reconcileBtn").disabled = !(txn && sett);
}

// ── Reconcile ─────────────────────────────────────────────────────────────
async function runReconciliation() {
  const txnFile  = document.getElementById("txnInput").files[0];
  const settFile = document.getElementById("settInput").files[0];
  if (!txnFile || !settFile) return;

  hide($("#uploadSection"));
  hide($("#uploadError"));
  show($("#loadingSection"));

  const fd = new FormData();
  fd.append("transactions", txnFile);
  fd.append("settlements",  settFile);

  try {
    const res = await fetch("/api/reconcile", { method: "POST", body: fd });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || "Server error");
    }
    const report = await res.json();
    state.report = report;
    renderDashboard(report);
  } catch (err) {
    hide($("#loadingSection"));
    show($("#uploadSection"));
    const alertEl = $("#uploadError");
    alertEl.textContent = `Error: ${err.message}`;
    show(alertEl);
  }
}

// ── Export CSV ────────────────────────────────────────────────────────────
async function exportCSV() {
  const txnFile  = document.getElementById("txnInput").files[0];
  const settFile = document.getElementById("settInput").files[0];
  if (!txnFile || !settFile) return;

  const fd = new FormData();
  fd.append("transactions", txnFile);
  fd.append("settlements",  settFile);

  const res = await fetch("/api/export-csv", { method: "POST", body: fd });
  if (!res.ok) return;
  const blob = await res.blob();
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "reconciliation_report.csv";
  a.click();
}

// ── Render dashboard ──────────────────────────────────────────────────────
function renderDashboard(r) {
  hide($("#loadingSection"));

  // Summary cards
  $("#cMatched").textContent     = r.matched_count.toLocaleString();
  $("#cDiscrepancy").textContent = r.discrepancy_count.toLocaleString();
  $("#cMissing").textContent     = r.missing_count.toLocaleString();
  $("#cOrphaned").textContent    = r.orphaned_count.toLocaleString();

  // Financial strip
  $("#fExpected").textContent  = fmtUSD(r.total_txn_amount_usd);
  $("#fSettled").textContent   = fmtUSD(r.total_settled_usd);
  $("#fAtRisk").textContent    = fmtUSD(r.at_risk_usd);
  $("#fMatchRate").textContent = `${r.match_rate_pct}%`;

  // Status pill
  const pill = $("#statusPill");
  pill.textContent = `${r.match_rate_pct}% matched`;
  show(pill);

  // Charts
  renderCharts(r);

  // Populate filter dropdowns
  const processors = [...new Set(r.transactions.map(t => t.processor).filter(Boolean))].sort();
  const countries  = [...new Set(r.transactions.map(t => t.country).filter(Boolean))].sort();
  populateSelect("processorFilter", processors);
  populateSelect("countryFilter",   countries);

  // Orphaned
  if (r.orphaned_count > 0) {
    show($("#orphanSection"));
    $("#orphanCount").textContent = r.orphaned_count;
    renderOrphans(r.orphaned_settlements);
  }

  // Table
  state.page = 1;
  applyFiltersAndRender();

  show($("#dashboard"));
}

function populateSelect(id, options) {
  const sel = document.getElementById(id);
  options.forEach(o => {
    const opt = document.createElement("option");
    opt.value = o; opt.textContent = o;
    sel.appendChild(opt);
  });
}

// ── Charts ─────────────────────────────────────────────────────────────────
function renderCharts(r) {
  // Destroy old charts
  Object.values(state.charts).forEach(c => c.destroy());
  state.charts = {};

  // 1. Status pie
  state.charts.status = new Chart($("#statusChart"), {
    type: "doughnut",
    data: {
      labels: ["Matched", "Discrepancy", "Missing"],
      datasets: [{
        data: [r.matched_count, r.discrepancy_count, r.missing_count],
        backgroundColor: ["#16A34A", "#D97706", "#DC2626"],
        borderWidth: 2,
        borderColor: "#fff",
      }],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: {
        legend: { position: "bottom", labels: { font: { size: 11 } } },
      },
    },
  });

  // 2. Processor bar (discrepancy USD)
  const procLabels = r.by_processor.map(p => p.processor);
  const procDisc   = r.by_processor.map(p => +(p.discrepancy_usd || 0).toFixed(2));
  state.charts.processor = new Chart($("#processorChart"), {
    type: "bar",
    data: {
      labels: procLabels,
      datasets: [{
        label: "Discrepancy (USD)",
        data: procDisc,
        backgroundColor: "#F59E0B",
        borderRadius: 6,
      }],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        y: { ticks: { callback: (v) => "$" + v.toLocaleString() }, grid: { color: "#F1F5F9" } },
        x: { grid: { display: false } },
      },
    },
  });

  // 3. Country bar (volume USD)
  const countryLabels = r.by_country.map(c => c.country);
  const countryVols   = r.by_country.map(c => +(c.total_usd || 0).toFixed(2));
  state.charts.country = new Chart($("#countryChart"), {
    type: "bar",
    data: {
      labels: countryLabels,
      datasets: [{
        label: "Volume (USD)",
        data: countryVols,
        backgroundColor: "#4F46E5",
        borderRadius: 6,
      }],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        y: { ticks: { callback: (v) => "$" + v.toLocaleString() }, grid: { color: "#F1F5F9" } },
        x: { grid: { display: false } },
      },
    },
  });
}

// ── Filter & sort ─────────────────────────────────────────────────────────
function applyFiltersAndRender() {
  let rows = [...(state.report?.transactions || [])];

  // Status filter
  if (state.statusFilter !== "all") {
    rows = rows.filter(r => r.recon_status === state.statusFilter);
  }
  // Processor filter
  if (state.processorFilter !== "all") {
    rows = rows.filter(r => r.processor === state.processorFilter);
  }
  // Country filter
  if (state.countryFilter !== "all") {
    rows = rows.filter(r => r.country === state.countryFilter);
  }
  // Search
  if (state.searchQuery) {
    const q = state.searchQuery.toLowerCase();
    rows = rows.filter(r =>
      (r.transaction_id || "").toLowerCase().includes(q) ||
      (r.booking_id     || "").toLowerCase().includes(q) ||
      (r.customer_ref   || "").toLowerCase().includes(q) ||
      (r.settlement_id  || "").toLowerCase().includes(q)
    );
  }

  // Sort
  switch (state.sortKey) {
    case "amount_usd_desc": rows.sort((a, b) => b.amount_usd - a.amount_usd); break;
    case "amount_usd_asc":  rows.sort((a, b) => a.amount_usd - b.amount_usd); break;
    case "diff_desc":       rows.sort((a, b) => Math.abs(b.amount_diff_usd) - Math.abs(a.amount_diff_usd)); break;
    case "timestamp_desc":  rows.sort((a, b) => (b.timestamp || "").localeCompare(a.timestamp || "")); break;
    case "timestamp_asc":   rows.sort((a, b) => (a.timestamp || "").localeCompare(b.timestamp || "")); break;
  }

  state.filteredRows = rows;
  renderTable(rows);
}

// ── Table render ──────────────────────────────────────────────────────────
function renderTable(rows) {
  const start = (state.page - 1) * state.pageSize;
  const pageRows = rows.slice(start, start + state.pageSize);

  const tbody = $("#reconTbody");
  tbody.innerHTML = "";

  if (pageRows.length === 0) {
    const tr = document.createElement("tr");
    tr.innerHTML = `<td colspan="10" style="text-align:center;padding:32px;color:var(--text-muted)">
      No transactions match the current filters.</td>`;
    tbody.appendChild(tr);
    renderPagination(rows.length);
    return;
  }

  pageRows.forEach((row, idx) => {
    const tr = document.createElement("tr");
    const globalIdx = start + idx;

    const statusBadge = statusBadgeHTML(row.recon_status);
    const diff = row.amount_diff_usd;
    let diffClass = "diff-zero", diffText = "—";
    if (row.settlement_id) {
      diffClass = diff > 0.01 ? "diff-pos" : diff < -0.01 ? "diff-neg" : "diff-zero";
      diffText  = diff >= 0 ? `+${fmtUSD(diff)}` : fmtUSD(diff);
    }

    tr.innerHTML = `
      <td>${statusBadge}</td>
      <td class="mono">${row.transaction_id || "—"}</td>
      <td>${fmtDate(row.timestamp)}</td>
      <td>${row.processor || "—"}</td>
      <td>${row.country  || "—"}</td>
      <td>${row.payment_method || "—"}</td>
      <td class="num">${fmtUSD(row.amount_usd)}</td>
      <td class="num ${diffClass}">${diffText}</td>
      <td class="mono">${row.settlement_id || "—"}</td>
      <td><button class="btn-detail" data-idx="${globalIdx}">Details</button></td>
    `;
    tbody.appendChild(tr);
  });

  // Attach detail button listeners
  tbody.querySelectorAll(".btn-detail").forEach(btn => {
    btn.addEventListener("click", () => {
      const i = parseInt(btn.dataset.idx);
      openModal(state.filteredRows[i]);
    });
  });

  renderPagination(rows.length);
}

function statusBadgeHTML(status) {
  const map = {
    matched:     ['badge-matched',     '✅ Matched'],
    discrepancy: ['badge-discrepancy', '⚠️ Discrepancy'],
    missing:     ['badge-missing',     '❌ Missing'],
  };
  const [cls, label] = map[status] || ['badge', status];
  return `<span class="badge ${cls}">${label}</span>`;
}

// ── Pagination ────────────────────────────────────────────────────────────
function renderPagination(total) {
  const pag = $("#pagination");
  pag.innerHTML = "";
  const pages = Math.ceil(total / state.pageSize);
  const cur = state.page;

  const info = document.createElement("span");
  info.className = "page-info";
  info.textContent = `${total} transactions`;
  pag.appendChild(info);

  if (pages <= 1) return;

  function makeBtn(label, page, disabled, active) {
    const btn = document.createElement("button");
    btn.className = "page-btn" + (active ? " active" : "");
    btn.textContent = label;
    btn.disabled = disabled;
    btn.addEventListener("click", () => { state.page = page; renderTable(state.filteredRows); });
    return btn;
  }

  pag.appendChild(makeBtn("←", cur - 1, cur <= 1, false));
  const startPage = Math.max(1, cur - 2);
  const endPage   = Math.min(pages, cur + 2);
  for (let p = startPage; p <= endPage; p++) {
    pag.appendChild(makeBtn(p, p, false, p === cur));
  }
  pag.appendChild(makeBtn("→", cur + 1, cur >= pages, false));
}

// ── Orphan table ──────────────────────────────────────────────────────────
function renderOrphans(orphans) {
  const tbody = $("#orphanTbody");
  tbody.innerHTML = "";
  orphans.forEach(o => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td class="mono">${o.settlement_id}</td>
      <td class="mono">${o.transaction_ref}</td>
      <td>${o.processor}</td>
      <td>${o.settlement_date}</td>
      <td class="num">${fmtNum(o.gross_amount)}</td>
      <td>${o.currency}</td>
      <td class="num">${fmtUSD(o.gross_amount_usd)}</td>
      <td><span class="badge badge-orphaned">🔍 No match</span></td>
    `;
    tbody.appendChild(tr);
  });
}

// ── Modal ─────────────────────────────────────────────────────────────────
function openModal(row) {
  const modal = $("#modal");
  $("#modalTitle").textContent = `Transaction — ${row.transaction_id}`;
  $("#modalBody").innerHTML = buildModalContent(row);
  show(modal);
  modal.focus();
}

function buildModalContent(r) {
  const hasSettlement = !!r.settlement_id;
  const diff = r.amount_diff_usd;
  const diffClass = diff > 0.01 ? "diff-pos" : diff < -0.01 ? "diff-neg" : "diff-zero";
  const diffText  = diff != null ? (diff >= 0 ? `+${fmtUSD(diff)}` : fmtUSD(diff)) : "—";

  let causeBlock = "";
  if (r.suggested_cause && r.recon_status === "discrepancy") {
    causeBlock = `
      <div class="cause-box">
        <div class="cause-title">⚠️ Suggested Cause</div>
        <div class="cause-text">${r.suggested_cause}</div>
      </div>`;
  } else if (r.recon_status === "missing") {
    causeBlock = `
      <div class="cause-box cause-box-miss">
        <div class="cause-title cause-title-miss">❌ Missing Settlement</div>
        <div class="cause-text">${r.suggested_cause || "No settlement entry found for this transaction."}</div>
      </div>`;
  }

  return `
    <div class="detail-grid">
      <div class="detail-section">
        <h4>Transaction</h4>
        ${detailRow("ID",             `<span class="mono">${r.transaction_id}</span>`)}
        ${detailRow("Booking",        r.booking_id)}
        ${detailRow("Customer",       r.customer_ref)}
        ${detailRow("Date",           fmtDate(r.timestamp))}
        ${detailRow("Amount",         `${fmtNum(r.amount)} ${r.currency}`)}
        ${detailRow("Amount (USD)",   fmtUSD(r.amount_usd))}
        ${detailRow("Method",         r.payment_method)}
        ${detailRow("Country",        r.country)}
        ${detailRow("Processor",      r.processor)}
        ${detailRow("Status",         `<span class="badge badge-${r.txn_status === 'completed' ? 'matched' : 'missing'}">${r.txn_status}</span>`)}
      </div>
      <div class="detail-section">
        <h4>Settlement</h4>
        ${hasSettlement ? `
          ${detailRow("Settlement ID", `<span class="mono">${r.settlement_id}</span>`)}
          ${detailRow("Batch",         r.batch_id || "—")}
          ${detailRow("Date",          r.settlement_date)}
          ${detailRow("Gross",         `${fmtNum(r.gross_amount)} ${r.settlement_currency}`)}
          ${detailRow("Fee",           `${fmtNum(r.fee_amount)} ${r.settlement_currency}`)}
          ${detailRow("Net",           `${fmtNum(r.net_amount)} ${r.settlement_currency}`)}
          ${detailRow("Gross (USD)",   fmtUSD(r.gross_amount_usd))}
          ${detailRow("Net (USD)",     fmtUSD(r.net_amount_usd))}
          ${detailRow("Diff (USD)",    `<span class="${diffClass}">${diffText}</span>`)}
          ${detailRow("Expected fee",  fmtUSD(r.expected_fee_usd))}
          ${detailRow("Actual fee",    fmtUSD(r.actual_fee_usd))}
          ${detailRow("Fee diff",      fmtUSD(r.fee_diff_usd))}
        ` : "<p style='color:var(--text-muted);font-size:.85rem'>No settlement found.</p>"}
      </div>
    </div>
    ${causeBlock}
  `;
}

function detailRow(key, val) {
  return `<div class="detail-row">
    <span class="detail-key">${key}</span>
    <span class="detail-val">${val || "—"}</span>
  </div>`;
}

// ── Sample data ───────────────────────────────────────────────────────────
async function loadSampleData() {
  try {
    const [txnRes, settRes] = await Promise.all([
      fetch("/transactions.csv"),
      fetch("/settlements.csv"),
    ]);
    if (!txnRes.ok || !settRes.ok) {
      alert("Sample data not found. Run generate_data.py first, then copy the CSVs to backend/static/.");
      return;
    }
    const [txnBlob, settBlob] = await Promise.all([txnRes.blob(), settRes.blob()]);
    const txnFile  = new File([txnBlob],  "transactions.csv",  { type: "text/csv" });
    const settFile = new File([settBlob], "settlements.csv", { type: "text/csv" });

    const dtTxn  = new DataTransfer(); dtTxn.items.add(txnFile);
    const dtSett = new DataTransfer(); dtSett.items.add(settFile);

    document.getElementById("txnInput").files  = dtTxn.files;
    document.getElementById("settInput").files = dtSett.files;
    document.getElementById("txnName").textContent  = txnFile.name;
    document.getElementById("settName").textContent = settFile.name;
    document.getElementById("txnDrop").classList.add("has-file");
    document.getElementById("settDrop").classList.add("has-file");
    checkBothFiles();
  } catch (err) {
    alert("Could not load sample data: " + err.message);
  }
}

// ── Event wiring ──────────────────────────────────────────────────────────
document.addEventListener("DOMContentLoaded", () => {
  setupDrop("txnDrop",  "txnInput",  "txnName");
  setupDrop("settDrop", "settInput", "settName");

  $("#reconcileBtn").addEventListener("click", runReconciliation);
  $("#loadSampleBtn").addEventListener("click", loadSampleData);
  $("#exportBtn").addEventListener("click", exportCSV);
  $("#resetBtn").addEventListener("click", () => {
    state.report = null;
    hide($("#dashboard"));
    show($("#uploadSection"));
    hide($("#statusPill"));
    // Reset file inputs
    ["txnInput", "settInput"].forEach(id => {
      document.getElementById(id).value = "";
    });
    document.getElementById("txnName").textContent  = "No file chosen";
    document.getElementById("settName").textContent = "No file chosen";
    ["txnDrop", "settDrop"].forEach(id => {
      document.getElementById(id).classList.remove("has-file");
    });
    document.getElementById("reconcileBtn").disabled = true;
    // Reset processor/country dropdowns
    ["processorFilter", "countryFilter"].forEach(id => {
      const sel = document.getElementById(id);
      while (sel.options.length > 1) sel.remove(1);
    });
    hide($("#orphanSection"));
  });

  // Status filter pills
  document.getElementById("statusFilters").addEventListener("click", (e) => {
    const btn = e.target.closest(".pill");
    if (!btn) return;
    $$(".pill").forEach(p => p.classList.remove("active"));
    btn.classList.add("active");
    state.statusFilter = btn.dataset.status;
    state.page = 1;
    applyFiltersAndRender();
  });

  // Select filters
  ["processorFilter", "countryFilter"].forEach(id => {
    document.getElementById(id).addEventListener("change", (e) => {
      if (id === "processorFilter") state.processorFilter = e.target.value;
      if (id === "countryFilter")   state.countryFilter   = e.target.value;
      state.page = 1;
      applyFiltersAndRender();
    });
  });

  // Search
  let searchTimer;
  $("#searchInput").addEventListener("input", (e) => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      state.searchQuery = e.target.value.trim();
      state.page = 1;
      applyFiltersAndRender();
    }, 200);
  });

  // Sort
  $("#sortSelect").addEventListener("change", (e) => {
    state.sortKey = e.target.value;
    state.page = 1;
    applyFiltersAndRender();
  });

  // Modal close
  $("#modalClose").addEventListener("click", () => hide($("#modal")));
  $("#modal").addEventListener("click", (e) => {
    if (e.target === $("#modal")) hide($("#modal"));
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") hide($("#modal"));
  });
});
