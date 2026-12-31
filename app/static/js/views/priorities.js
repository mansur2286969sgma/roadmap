/** Defect registry table: filters, search, sorting, CSV link. */
import { $, $$ } from "../core/dom.js";
import { badge, locationText, money, roads, statuses, types } from "../core/format.js";
import { state } from "../core/state.js";

export function tableRows() {
  const kind = $("#table-kind").value,
    status = $("#table-status").value;
  const query = $("#table-search").value.trim().replace(/^#/, "");
  const { key, direction } = state.tableSort;
  return state.defects
    .filter(
      (d) =>
        (!kind || d.defect_type === kind) &&
        (!status || d.status === status) &&
        (!query || String(d.id).startsWith(query)),
    )
    .sort((a, b) => direction * (a[key] - b[key]) || b.priority - a.priority || a.id - b.id);
}

export function drawTable() {
  const visible = tableRows();
  $("#table-count").textContent = visible.length;
  $$("[data-sort]").forEach((button) => {
    const active = button.dataset.sort === state.tableSort.key;
    button
      .closest("th")
      .setAttribute(
        "aria-sort",
        active ? (state.tableSort.direction < 0 ? "descending" : "ascending") : "none",
      );
    button.dataset.direction = active ? (state.tableSort.direction < 0 ? "↓" : "↑") : "";
  });
  const params = new URLSearchParams();
  if ($("#table-kind").value) params.set("defect_type", $("#table-kind").value);
  if ($("#table-status").value) params.set("status", $("#table-status").value);
  $("#export-csv").href = `/defects/export.csv${params.size ? "?" + params : ""}`;
  $("#priority-table").innerHTML = visible.length
    ? visible
        .map(
          (d) =>
            `<tr><td><strong>${types[d.defect_type]} <span class="muted">#${d.id}</span></strong><small>${locationText(d)} · ${roads[d.road_class]}</small></td><td>${badge(d)}</td><td><span class="severity-dots" role="img" aria-label="${d.max_severity} из 5">${"●".repeat(d.max_severity)}<span class="severity-rest">${"●".repeat(5 - d.max_severity)}</span></span></td><td data-label="Сообщений:">${d.confirmations_count}</td><td>${money(d.estimated_cost)}</td><td><span class="status-badge ${d.status}">${statuses[d.status]}</span></td><td><button class="row-detail" data-defect="${d.id}" aria-label="Открыть дефект ${d.id}">↗</button></td></tr>`,
        )
        .join("")
    : '<tr><td colspan="7" class="empty">По выбранным фильтрам дефектов нет.</td></tr>';
}

$("#table-kind").addEventListener("change", drawTable);

$("#table-status").addEventListener("change", drawTable);

$("#table-search").addEventListener("input", drawTable);
