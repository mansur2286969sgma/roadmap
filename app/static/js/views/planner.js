/** Budget planner: recommended plan, sensitivity check, plan on map, CSV. */
import { api } from "../core/api.js";
import { $, $$, escapeHtml } from "../core/dom.js";
import { badge, money, roads, score, types } from "../core/format.js";
import { planViews, state } from "../core/state.js";
import { busy, notice } from "../core/ui.js";
import { showView } from "../main.js";
import { drawMap } from "./map.js";
import {
  applyScenario,
  assertSavedWeights,
  persistScenarios,
  readSavedScenarios,
  validateScenario,
} from "./scenarios.js";

export function invalidatePlan() {
  state.dataVersion++;
  planViews.clear();
  state.mapPlan = null;
  $("#map-plan-banner").hidden = true;
  $("#plan-result").hidden = true;
  $("#plan-placeholder").hidden = false;
  ["#sensitivity-result", "#comparison-result", "#required-result"].forEach((id) => {
    $(id).innerHTML = "";
  });
  drawMap();
  updateRequiredOptions();
}

export function renderPlan(plan) {
  planViews.set("main", { plan, title: "Рекомендуемый план" });
  $("#plan-placeholder").hidden = true;
  const target = $("#plan-result");
  target.hidden = false;
  const usage = plan.budget ? (plan.spent / plan.budget) * 100 : 0;
  target.innerHTML = `<div class="plan-metrics"><div class="plan-metric">Ремонтов в плане<strong>${plan.selected.length}</strong></div><div class="plan-metric">Расходы<strong>${money(plan.spent)}</strong></div><div class="plan-metric">Суммарная польза<strong>${score(plan.total_benefit)}</strong></div></div><article class="card"><div class="plan-summary"><div><h2>Рекомендуемый план</h2><small class="plan-scenario-label">${escapeHtml(state.scenarioName)} · остаток ${money(plan.remaining)}</small></div>${plan.selected.length ? '<div class="plan-actions"><button class="button secondary compact-button" data-plan-csv="main"><svg><use href="#i-download"/></svg>CSV</button><button class="button secondary compact-button" data-map-plan="main">Показать на карте ↗</button></div>' : ""}</div><div class="budget-progress" role="img" aria-label="Использовано ${Math.round(usage)}% бюджета"><div style="width:${usage}%"></div></div>${plan.selected.length ? renderRepairList(plan.selected) : '<p class="empty">При этом бюджете нет подходящих ремонтов.</p>'}<details class="rejected-details"><summary>Почему остальные не вошли? <span class="count-pill">${plan.rejected.length}</span></summary>${plan.rejected.map((r) => `<div class="rejected-row"><span><button class="defect-text-button" data-defect="${r.defect.id}">${types[r.defect.defect_type]} #${r.defect.id}</button><small>${money(r.defect.estimated_cost)}</small></span><span>${escapeHtml(r.reason)}${["new", "confirmed"].includes(r.defect.status) && r.defect.estimated_cost <= plan.budget ? `<button class="required-link" data-choose-required="${r.defect.id}">А если включить? →</button>` : ""}</span></div>`).join("")}</details></article>`;
}

export function renderRepairList(selected) {
  const row = (d) =>
    `<div class="plan-item">${badge(d)}<div class="plan-item-main"><strong>${types[d.defect_type]} #${d.id}</strong><small>${roads[d.road_class]} · ${d.confirmations_count} сообщ. · ${d.max_severity}/5</small></div><strong>${money(d.estimated_cost)}</strong><button class="row-detail" data-defect="${d.id}" aria-label="Объяснение выбора дефекта ${d.id}">↗</button></div>`;
  return (
    selected.slice(0, 6).map(row).join("") +
    (selected.length > 6
      ? `<details class="plan-repairs-detail"><summary>Ещё ${selected.length - 6} ремонтов в плане</summary>${selected.slice(6).map(row).join("")}</details>`
      : "")
  );
}

$("#budget").addEventListener("input", () => {
  invalidatePlan();
  $$("[data-budget]").forEach((b) =>
    b.classList.toggle("selected", b.dataset.budget === $("#budget").value),
  );
});

$("#sensitivity-factor").addEventListener("change", () => {
  state.dataVersion++;
  $("#sensitivity-result").innerHTML = "";
});

$("#plan-form").addEventListener("submit", (event) => {
  event.preventDefault();
  busy(event.target, async () => {
    assertSavedWeights();
    const version = state.dataVersion;
    const result = await api("/plan", { method: "POST", body: JSON.stringify(planPayload()) });
    if (version === state.dataVersion) renderPlan(result);
  });
});

$("#sensitivity-form").addEventListener("submit", (event) => {
  event.preventDefault();
  busy(event.target, async () => {
    assertSavedWeights();
    if (!$("#plan-form").reportValidity()) return;
    const version = state.dataVersion;
    const result = await api("/plan/sensitivity", {
      method: "POST",
      body: JSON.stringify(planPayload({ factor: $("#sensitivity-factor").value })),
    });
    if (version !== state.dataVersion) return;
    renderPlan(result.baseline);
    $("#sensitivity-result").innerHTML =
      `<div class="sensitivity-result-grid">${result.scenarios.map((s) => `<div class="scenario ${s.selection_changed ? "changed" : ""}"><strong>${s.change_percent > 0 ? "+" : ""}${s.change_percent}% · ${s.selection_changed ? "Состав изменился" : "Выбор устойчив"}</strong><span>${s.plan.selected.length} ремонтов · ${money(s.plan.spent)}</span><br><span>Суммарная польза: ${score(s.plan.total_benefit)}</span>${s.selection_changed ? `<br>Добавлены: ${s.added_ids.map((id) => "#" + id).join(", ") || "—"}<br>Исключены: ${s.removed_ids.map((id) => "#" + id).join(", ") || "—"}` : "<br>Тот же набор дефектов в плане."}</div>`).join("")}</div>`;
  });
});

export function planPayload(extra = {}) {
  assertSavedWeights();
  return {
    budget: Number($("#budget").value),
    weights: validateScenario(state.currentWeights),
    ...extra,
  };
}

export function updateRequiredOptions() {
  const select = $("#required-defect"),
    previous = select.value,
    budget = Number($("#budget").value);
  const available = state.defects.filter((d) => ["new", "confirmed"].includes(d.status));
  select.innerHTML =
    '<option value="">Выберите дефект</option>' +
    available
      .map(
        (d) =>
          `<option value="${d.id}" ${d.estimated_cost > budget ? "disabled" : ""}>${types[d.defect_type]} #${d.id} · ${money(d.estimated_cost)}${d.estimated_cost > budget ? " · дороже бюджета" : ""}</option>`,
      )
      .join("");
  if (available.some((d) => String(d.id) === previous && d.estimated_cost <= budget))
    select.value = previous;
}

export function showPlanOnMap(key) {
  const entry = planViews.get(key);
  if (!entry || !entry.plan.selected.length) {
    notice("В этом плане пока нет ремонтов для отображения.");
    return;
  }
  if (!state.map) {
    notice("Карта пока недоступна.");
    return;
  }
  state.mapPlan = entry.plan;
  $("#map-plan-title").textContent = entry.title;
  $("#map-plan-caption").textContent =
    `${state.scenarioName} · ${entry.plan.selected.length} ремонтов · ${money(entry.plan.spent)} из ${money(entry.plan.budget)}`;
  $("#map-plan-banner").hidden = false;
  $("#map-plan-only").checked = true;
  state.mapKind = "";
  $("#map-status").value = "";
  $$("[data-kind]").forEach((b) => b.classList.toggle("selected", b.dataset.kind === ""));
  showView("map");
  drawMap();
  requestAnimationFrame(() => {
    state.map.invalidateSize();
    state.map.fitBounds(L.latLngBounds(entry.plan.selected.map((d) => [d.lat, d.lon])), {
      padding: [35, 35],
      maxZoom: 16,
      animate: false,
    });
  });
  $("#map-plan-banner").scrollIntoView({ block: "start", behavior: "instant" });
}

document.addEventListener("click", (event) => {
  const onMap = event.target.closest("[data-map-plan]");
  if (onMap) showPlanOnMap(onMap.dataset.mapPlan);
  const choose = event.target.closest("[data-choose-required]");
  if (choose) {
    $("#required-defect").value = choose.dataset.chooseRequired;
    state.requiredVersion++;
    $("#required-result").innerHTML = "";
    $("#required-form").scrollIntoView({ block: "center", behavior: "instant" });
    $("#required-defect").focus();
  }
  const preset = event.target.closest("[data-scenario]");
  if (preset) {
    const key = preset.dataset.scenario;
    const presets = {
      severity: {
        name: "Серьёзность",
        weights: { severity: 0.65, confirmations: 0.15, road_class: 0.1, age: 0.1 },
      },
      traffic: {
        name: "Важные дороги",
        weights: { severity: 0.3, confirmations: 0.1, road_class: 0.5, age: 0.1 },
      },
      residents: {
        name: "Голос жителей",
        weights: { severity: 0.25, confirmations: 0.5, road_class: 0.1, age: 0.15 },
      },
    };
    try {
      applyScenario(
        key === "global" ? state.globalWeights : presets[key].weights,
        key === "global" ? "Общие веса" : presets[key].name,
        key,
      );
    } catch (error) {
      notice(error.message);
    }
  }
  const load = event.target.closest("[data-load-scenario]");
  if (load) {
    const item = readSavedScenarios()[Number(load.dataset.loadScenario)];
    if (item) applyScenario(item.weights, item.name);
  }
  const remove = event.target.closest("[data-delete-scenario]");
  if (remove) {
    try {
      const items = readSavedScenarios();
      items.splice(Number(remove.dataset.deleteScenario), 1);
      persistScenarios(items);
      $("#scenario-storage-message").textContent = "Сценарий удалён из этого браузера.";
    } catch (error) {
      notice(error.message);
    }
  }
});

export function downloadCsv(filename, header, rows) {
  const escape = (value) => {
    const text = String(value);
    return /[";\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  };
  const body = [header, ...rows].map((row) => row.map(escape).join(";")).join("\r\n");
  const url = URL.createObjectURL(new Blob(["\ufeff" + body], { type: "text/csv;charset=utf-8" }));
  const link = Object.assign(document.createElement("a"), { href: url, download: filename });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function exportPlan(key) {
  const entry = planViews.get(key);
  if (!entry) return;
  const comma = (n, digits) => n.toFixed(digits).replace(".", ",");
  downloadCsv(
    `road-priority-plan-${entry.plan.budget}.csv`,
    ["№", "ID", "Тип", "Приоритет", "Стоимость, ₸", "Класс дороги", "Широта", "Долгота"],
    entry.plan.selected.map((d, i) => [
      i + 1,
      d.id,
      types[d.defect_type],
      comma(d.priority, 4),
      d.estimated_cost,
      roads[d.road_class],
      comma(d.lat, 6),
      comma(d.lon, 6),
    ]),
  );
}
