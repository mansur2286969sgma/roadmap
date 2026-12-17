"use strict";
const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];
const types = {
  pothole: "Яма",
  bump: "Кочка",
  manhole: "Просевший люк",
  marking: "Повреждённая разметка",
};
const statuses = {
  new: "Новый",
  confirmed: "Подтверждён",
  in_progress: "В работе",
  fixed: "Устранён",
};
const roads = {
  local: "Местная дорога",
  main: "Основная дорога",
  arterial: "Магистральная дорога",
};
const factors = {
  severity: "Серьёзность",
  confirmations: "Подтверждения",
  road_class: "Класс дороги",
  age: "Давность",
};
const factorHints = {
  severity: "Оценка повреждения от 1 до 5",
  confirmations: "Логарифм числа сообщений, до 100",
  road_class: "Значимость дороги для города",
  age: "Рост с насыщением, масштаб — 30 дней",
};
const nextStatus = { new: "confirmed", confirmed: "in_progress", in_progress: "fixed" };
const number = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 0 });
const decimal = new Intl.NumberFormat("ru-RU", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
const money = (n) => `${number.format(n)} ₸`;
const score = (n) => decimal.format(n);
const escapeHtml = (s) =>
  String(s).replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
const level = (n) => (n >= 0.65 ? "high" : n >= 0.4 ? "medium" : "low");
const badge = (d) => `<span class="score-badge ${level(d.priority)}">${score(d.priority)}</span>`;
const locationText = (d) => `${d.lat.toFixed(5)}, ${d.lon.toFixed(5)}`;
let defects = [],
  currentWeights = {},
  map,
  reportMap,
  markerLayer,
  reportMarker;
let globalWeights = {},
  scenarioName = "Общие веса",
  mapPlan = null;
let comparisonVersion = 0,
  requiredVersion = 0;
const planViews = new Map();
let mapKind = "",
  dataVersion = 0,
  weightsDirty = false,
  activeView = "map";

async function api(path, options = {}) {
  let response;
  try {
    response = await fetch(path, {
      ...options,
      headers: { "Content-Type": "application/json", ...options.headers },
    });
  } catch {
    throw new Error("Нет связи с сервером. Проверьте, запущен ли Docker, и обновите страницу.");
  }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = body.detail;
    throw new Error(
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? "Проверьте введённые значения. Координаты, серьёзность и бюджет должны быть в допустимых пределах."
          : "Не удалось выполнить запрос. Попробуйте ещё раз.",
    );
  }
  return body;
}
function notice(message, success = false) {
  const el = $("#notice");
  el.textContent = message;
  el.hidden = false;
  el.classList.toggle("success", success);
  el.scrollIntoView({ block: "nearest", behavior: "instant" });
}
async function busy(form, action) {
  const button = form.querySelector('[type="submit"]');
  if (button.disabled) return;
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
  try {
    await action();
  } catch (error) {
    notice(error.message);
  } finally {
    button.disabled = false;
    button.removeAttribute("aria-busy");
  }
}
function showView(name) {
  if (!$("#view-" + name)) name = "map";
  const changed = name !== activeView;
  activeView = name;
  $$(".view").forEach((el) => el.classList.toggle("active", el.id === "view-" + name));
  $$(".nav-item").forEach((el) => {
    el.classList.toggle("active", el.dataset.view === name);
    el.setAttribute("aria-current", el.dataset.view === name ? "page" : "false");
  });
  $("#crumb").textContent = {
    map: "Карта города",
    scanner: "ИИ-Сканер дорог",
    report: "Сообщить о дефекте",
    priorities: "Приоритеты",
    planner: "Планировщик бюджета",
  }[name];
  if (location.hash !== "#" + name) history.replaceState(null, "", "#" + name);
  if (changed) window.scrollTo({ top: 0, behavior: "instant" });
  if (name === "map" && map) requestAnimationFrame(() => map.invalidateSize());
  if (name === "report") initReportMap();
}
function initMap(config) {
  if (!window.L) {
    notice("Не удалось загрузить библиотеку карты. Таблица и планировщик доступны.");
    return;
  }
  map = L.map("map", { zoomControl: false }).setView([config.lat, config.lon], 13);
  L.control.zoom({ position: "bottomright" }).addTo(map);
  const tiles = addTiles(map);
  tiles.on("tileerror", () => {
    $("#tile-warning").hidden = false;
  });
  markerLayer = L.layerGroup().addTo(map);
}
function addTiles(target) {
  return L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution:
      '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors',
  }).addTo(target);
}
function initReportMap() {
  if (!window.L || !map) return;
  if (!reportMap) {
    reportMap = L.map("report-map").setView(map.getCenter(), 14);
    addTiles(reportMap);
    reportMap.on("click", (event) => {
      $("#report-lat").value = event.latlng.lat.toFixed(6);
      $("#report-lon").value = event.latlng.lng.toFixed(6);
      updateReportMarker();
    });
  }
  requestAnimationFrame(() => reportMap.invalidateSize());
}
function updateReportMarker() {
  if (!reportMap) return;
  const lat = Number($("#report-lat").value),
    lon = Number($("#report-lon").value);
  if (
    !$("#report-lat").value ||
    !$("#report-lon").value ||
    Math.abs(lat) > 90 ||
    Math.abs(lon) > 180
  )
    return;
  if (reportMarker) reportMarker.setLatLng([lat, lon]);
  else
    reportMarker = L.marker([lat, lon], {
      icon: L.divIcon({ className: "report-pin", iconSize: [18, 18], iconAnchor: [9, 9] }),
    }).addTo(reportMap);
}
function drawMap() {
  const planIds = mapPlan ? new Set(mapPlan.selected.map((d) => d.id)) : null;
  let visible = defects.filter(
    (d) =>
      (!mapKind || d.defect_type === mapKind) &&
      (!$("#map-status").value || d.status === $("#map-status").value),
  );
  if (planIds && $("#map-plan-only").checked) visible = visible.filter((d) => planIds.has(d.id));
  $("#map-count").textContent = planIds
    ? `${visible.length} на карте · ${planIds.size} в плане`
    : `${number.format(visible.length)} дефектов на карте`;
  $(".map-card .map-footer").innerHTML = planIds
    ? '<span>План ремонтов</span><span><i class="dot low"></i>Выбранные</span><span><i class="dot" style="background:#9ea898"></i>Остальные</span><span class="map-hint">Нажмите на точку для объяснения</span>'
    : '<span>Приоритет</span><span><i class="dot low"></i>Низкий</span><span><i class="dot medium"></i>Средний</span><span><i class="dot high"></i>Высокий</span><span class="map-hint">Нажмите на точку для объяснения</span>';
  if (!markerLayer) return;
  markerLayer.clearLayers();
  const overrides = new Map(
    mapPlan
      ? [...mapPlan.selected, ...mapPlan.rejected.map((r) => r.defect)].map((d) => [d.id, d])
      : [],
  );
  [...visible]
    .sort(
      (a, b) =>
        Number(planIds?.has(a.id) || false) - Number(planIds?.has(b.id) || false) ||
        a.priority - b.priority,
    )
    .forEach((original) => {
      const d = overrides.get(original.id) || original,
        chosen = planIds?.has(d.id);
      const color = chosen
        ? "#256c50"
        : planIds
          ? "#9ea898"
          : d.status === "fixed"
            ? "#9aab98"
            : { high: "#ca6651", medium: "#d6a052", low: "#52866a" }[level(d.priority)];
      const marker = L.circleMarker([d.lat, d.lon], {
        radius: chosen ? 9 : d.priority >= 0.65 ? 7 : 5.5,
        color: chosen ? "#dfecc1" : "#fff",
        weight: chosen ? 3 : 1.8,
        fillColor: color,
        fillOpacity: planIds && !chosen ? 0.18 : d.status === "fixed" ? 0.45 : 0.95,
      }).addTo(markerLayer);
      const popup = document.createElement("div");
      popup.innerHTML = `<div class="popup-header"><strong>${types[d.defect_type]} #${d.id}</strong>${badge(d)}</div><div class="popup-subtitle">${roads[d.road_class]} · ${statuses[d.status]}${chosen ? " · В выбранном плане" : ""}</div>${Object.entries(
        d.explanation,
      )
        .map(
          ([key, part]) =>
            `<div class="popup-factor"><span>${factors[key]}</span><strong>+${score(part.contribution)}</strong></div>`,
        )
        .join("")}<button class="popup-button">Объяснение и статус →</button>`;
      popup.querySelector("button").addEventListener("click", () => openDefect(d.id));
      marker
        .bindPopup(popup)
        .bindTooltip(
          `${chosen ? "В плане · " : ""}${types[d.defect_type]} #${d.id} · ${score(d.priority)}`,
        );
    });
}

function drawTable() {
  const visible = defects.filter(
    (d) =>
      (!$("#table-kind").value || d.defect_type === $("#table-kind").value) &&
      (!$("#table-status").value || d.status === $("#table-status").value),
  );
  $("#table-count").textContent = visible.length;
  $("#priority-table").innerHTML = visible.length
    ? visible
        .map(
          (d) =>
            `<tr><td><strong>${types[d.defect_type]} <span class="muted">#${d.id}</span></strong><small>${locationText(d)} · ${roads[d.road_class]}</small></td><td>${badge(d)}</td><td><span class="severity-dots" aria-label="${d.max_severity} из 5">${"●".repeat(d.max_severity)}<span style="color:#e0e6d9">${"●".repeat(5 - d.max_severity)}</span></span></td><td>${d.confirmations_count}</td><td>${money(d.estimated_cost)}</td><td><span class="status-badge ${d.status}">${statuses[d.status]}</span></td><td><button class="row-detail" data-defect="${d.id}" aria-label="Открыть дефект ${d.id}">↗</button></td></tr>`,
        )
        .join("")
    : '<tr><td colspan="7" class="empty">По выбранным фильтрам дефектов нет.</td></tr>';
}
async function refresh() {
  const [stats, items] = await Promise.all([api("/stats"), api("/defects")]);
  defects = items;
  $("#stat-reports").textContent = number.format(stats.reports_count);
  $("#stat-defects").textContent = number.format(stats.defects_count);
  $("#stat-high").textContent = defects.filter(
    (d) => d.priority >= 0.65 && d.status !== "fixed",
  ).length;
  $("#stat-fixed").textContent = stats.by_status.fixed || 0;
  $("#stat-fixed-share").textContent = stats.defects_count
    ? `${Math.round(((stats.by_status.fixed || 0) / stats.defects_count) * 100)}% от всех дефектов`
    : "История решений сохраняется";
  $("#stat-dedup").textContent =
    `${number.format(Math.max(0, stats.reports_count - stats.defects_count))} повторных сообщений объединено`;
  $("#nav-count").textContent = defects.filter((d) =>
    ["new", "confirmed"].includes(d.status),
  ).length;
  $("#urgent-list").innerHTML =
    stats.top_10
      .slice(0, 4)
      .map(
        (d, i) =>
          `<button class="urgent-item" data-defect="${d.id}"><span class="urgent-rank">${String(i + 1).padStart(2, "0")}</span><span><strong>${types[d.defect_type]} #${d.id}</strong><small>${d.confirmations_count} сообщ. · серьёзность ${d.max_severity}/5</small></span><span class="urgent-score">${badge(d)}</span></button>`,
      )
      .join("") || '<p class="empty">Нет дефектов для планирования.</p>';
  if (!map) initMap(stats.map);
  drawMap();
  drawTable();
  updateRequiredOptions();
  if (activeView === "report") initReportMap();
}
async function openDefect(id) {
  const dialog = $("#defect-dialog"),
    body = $("#defect-detail");
  if (!dialog.open) dialog.showModal();
  body.innerHTML = '<p class="loading-inline">Загружаем объяснение…</p>';
  try {
    const live = await api(`/defects/${id}`);
    const context =
      activeView === "planner"
        ? planViews.get("main")?.plan
        : activeView === "map"
          ? mapPlan
          : null;
    const snapshot = context
      ? [...context.selected, ...context.rejected.map((r) => r.defect)].find((d) => d.id === id)
      : null;
    const d = { ...live, ...snapshot, status: live.status, status_history: live.status_history };
    if (!dialog.open) return;
    body.innerHTML = `<div class="detail-heading"><h2>${types[d.defect_type]} #${d.id}</h2>${badge(d)}</div><div class="detail-location">${locationText(d)} · ${roads[d.road_class]}</div><span class="status-badge ${d.status}">${statuses[d.status]}</span><div class="detail-info"><span>Серьёзность <strong>${d.max_severity}/5</strong></span><span>Сообщений <strong>${d.confirmations_count}</strong></span><span>Ремонт <strong>${money(d.estimated_cost)}</strong></span></div><h3>Из чего складывается приоритет</h3>${Object.entries(
      d.explanation,
    )
      .map(
        ([key, p]) =>
          `<div class="factor-row"><div class="factor-label"><span>${factors[key]} · вес ${number.format(p.weight * 100)}%</span><strong>+${score(p.contribution)}</strong></div><div class="factor-bar"><span style="width:${p.contribution * 100}%"></span></div></div>`,
      )
      .join(
        "",
      )}<p class="detail-caption">${snapshot ? `Сценарий: ${escapeHtml(scenarioName)}. ` : "Общие веса. "}Вклад = нормализованный фактор × вес. Сумма вкладов: ${score(d.priority)} из 1.<br>Первое сообщение: ${new Date(d.first_reported_at).toLocaleDateString("ru-RU")}. Стоимость демонстрационная.</p>${nextStatus[d.status] ? `<form class="detail-status-form" id="status-form"><label>Следующий статус<select name="status"><option value="${nextStatus[d.status]}">${statuses[nextStatus[d.status]]}</option></select></label><button type="submit" class="button primary">Обновить</button></form>` : '<p class="detail-caption">Дефект устранён. Новое сообщение создаст новый дефект.</p>'}<ul class="history-list">${d.status_history.map((h) => `<li>${new Date(h.changed_at).toLocaleString("ru-RU")} · ${statuses[h.old_status]} → ${statuses[h.new_status]}</li>`).join("")}</ul>`;
    const form = $("#status-form");
    if (form)
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        busy(form, async () => {
          await api(`/defects/${id}/status`, {
            method: "PATCH",
            body: JSON.stringify({ status: form.elements.status.value }),
          });
          invalidatePlan();
          await refresh();
          await openDefect(id);
        });
      });
  } catch (error) {
    body.innerHTML = `<p class="error-text">${escapeHtml(error.message)}</p>`;
  }
}
function invalidatePlan() {
  dataVersion++;
  planViews.clear();
  mapPlan = null;
  $("#map-plan-banner").hidden = true;
  $("#plan-result").hidden = true;
  $("#plan-placeholder").hidden = false;
  ["#sensitivity-result", "#comparison-result", "#required-result"].forEach((id) => {
    $(id).innerHTML = "";
  });
  drawMap();
  updateRequiredOptions();
}
function renderPlan(plan) {
  planViews.set("main", { plan, title: "Рекомендуемый план" });
  $("#plan-placeholder").hidden = true;
  const target = $("#plan-result");
  target.hidden = false;
  const usage = plan.budget ? (plan.spent / plan.budget) * 100 : 0;
  target.innerHTML = `<div class="plan-metrics"><div class="plan-metric">Ремонтов в плане<strong>${plan.selected.length}</strong></div><div class="plan-metric">Расходы<strong>${money(plan.spent)}</strong></div><div class="plan-metric">Суммарный приоритет<strong>${score(plan.total_priority)}</strong></div></div><article class="card"><div class="plan-summary"><div><h2>Рекомендуемый план</h2><small class="plan-scenario-label">${escapeHtml(scenarioName)} · остаток ${money(plan.remaining)}</small></div>${plan.selected.length ? '<button class="button secondary compact-button" data-map-plan="main">Показать на карте ↗</button>' : ""}</div><div class="budget-progress" aria-label="Использовано ${Math.round(usage)}% бюджета"><div style="width:${usage}%"></div></div>${plan.selected.length ? renderRepairList(plan.selected) : '<p class="empty">При этом бюджете нет подходящих ремонтов.</p>'}<details class="rejected-details"><summary>Почему остальные не вошли? <span class="count-pill">${plan.rejected.length}</span></summary>${plan.rejected.map((r) => `<div class="rejected-row"><span><button class="defect-text-button" data-defect="${r.defect.id}">${types[r.defect.defect_type]} #${r.defect.id}</button><small>${money(r.defect.estimated_cost)}</small></span><span>${escapeHtml(r.reason)}${["new", "confirmed"].includes(r.defect.status) && r.defect.estimated_cost <= plan.budget ? `<button class="required-link" data-choose-required="${r.defect.id}">А если включить? →</button>` : ""}</span></div>`).join("")}</details></article>`;
}

function renderRepairList(selected) {
  const row = (d) =>
    `<div class="plan-item">${badge(d)}<div class="plan-item-main"><strong>${types[d.defect_type]} #${d.id}</strong><small>${roads[d.road_class]} · ${d.confirmations_count} сообщ. · ${d.max_severity}/5</small></div><strong>${money(d.estimated_cost)}</strong><button class="row-detail" data-defect="${d.id}" aria-label="Объяснение выбора дефекта ${d.id}">↗</button></div>`;
  return (
    selected.slice(0, 6).map(row).join("") +
    (selected.length > 6
      ? `<details class="plan-repairs-detail"><summary>Ещё ${selected.length - 6} ремонтов в плане</summary>${selected.slice(6).map(row).join("")}</details>`
      : "")
  );
}

function drawWeights(weights) {
  currentWeights = { ...weights };
  const percentages = normalizePercentages(
    Object.fromEntries(Object.entries(weights).map(([key, v]) => [key, v * 100])),
  );
  $("#weight-sliders").innerHTML = Object.entries(percentages)
    .map(
      ([key, value]) =>
        `<div class="weight-control"><label for="weight-${key}">${factors[key]}<output id="output-${key}" for="weight-${key}">${value}%</output></label><input id="weight-${key}" type="range" min="0" max="100" step="1" value="${value}" data-weight="${key}"><small>${factorHints[key]}</small></div>`,
    )
    .join("");
  $$("[data-weight]").forEach((el) =>
    el.addEventListener("input", () => {
      weightsDirty = true;
      $("#weights-message").textContent = "Веса изменены. Примените их к своему сценарию.";
      $$("[data-scenario]").forEach((b) => b.classList.remove("selected"));
      updateWeightTotal();
      invalidatePlan();
    }),
  );
  updateWeightTotal();
}

function readWeightPercentages() {
  return Object.fromEntries($$("[data-weight]").map((el) => [el.dataset.weight, Number(el.value)]));
}
function updateWeightTotal() {
  const total = Object.values(readWeightPercentages()).reduce((a, b) => a + b, 0);
  $("#weights-total").textContent = `${total}%`;
  $("#weights-total").classList.toggle("invalid", total !== 100);
  $$("[data-weight]").forEach((el) => {
    $("#output-" + el.dataset.weight).textContent = el.value + "%";
  });
}
function assertSavedWeights() {
  if (weightsDirty)
    throw new Error("Сначала примените веса к своему сценарию или выберите готовый вариант.");
}
document.addEventListener("click", (event) => {
  const nav = event.target.closest("[data-view],[data-go]");
  if (nav) showView(nav.dataset.view || nav.dataset.go);
  const detail = event.target.closest("[data-defect]");
  if (detail) openDefect(Number(detail.dataset.defect));
  const kind = event.target.closest("[data-kind]");
  if (kind) {
    mapKind = kind.dataset.kind;
    $$("[data-kind]").forEach((b) => b.classList.toggle("selected", b === kind));
    drawMap();
  }
  const preset = event.target.closest("[data-budget]");
  if (preset) {
    $("#budget").value = preset.dataset.budget;
    $$("[data-budget]").forEach((b) => b.classList.toggle("selected", b === preset));
    invalidatePlan();
  }
});
$(".brand").addEventListener("click", () => showView("map"));
window.addEventListener("hashchange", () => showView(location.hash.slice(1)));
$("#close-dialog").addEventListener("click", () => $("#defect-dialog").close());
$("#defect-dialog").addEventListener("click", (event) => {
  if (event.target === $("#defect-dialog")) {
    const r = event.target.getBoundingClientRect();
    if (
      event.clientX < r.left ||
      event.clientX > r.right ||
      event.clientY < r.top ||
      event.clientY > r.bottom
    )
      event.target.close();
  }
});
$("#map-status").addEventListener("change", drawMap);
$("#table-kind").addEventListener("change", drawTable);
$("#table-status").addEventListener("change", drawTable);
$("#severity").addEventListener("input", (event) => {
  $("#severity-value").textContent = event.target.value + " из 5";
});
[$("#report-lat"), $("#report-lon")].forEach((el) =>
  el.addEventListener("change", updateReportMarker),
);
$("#budget").addEventListener("input", () => {
  invalidatePlan();
  $$("[data-budget]").forEach((b) =>
    b.classList.toggle("selected", b.dataset.budget === $("#budget").value),
  );
});
$("#sensitivity-factor").addEventListener("change", () => {
  dataVersion++;
  $("#sensitivity-result").innerHTML = "";
});
$("#report-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const form = event.target;
  busy(form, async () => {
    const data = Object.fromEntries(new FormData(form));
    for (const key of ["lat", "lon", "severity"]) data[key] = Number(data[key]);
    data.description = data.description.trim() || null;
    const result = await api("/reports", { method: "POST", body: JSON.stringify(data) });
    $("#report-result").textContent =
      `Сообщение #${result.id} принято. Дефект #${result.defect_id} доступен на карте и в реестре.`;
    form.elements.description.value = "";
    invalidatePlan();
    await refresh();
  });
});
$("#plan-form").addEventListener("submit", (event) => {
  event.preventDefault();
  busy(event.target, async () => {
    assertSavedWeights();
    const version = dataVersion;
    const result = await api("/plan", { method: "POST", body: JSON.stringify(planPayload()) });
    if (version === dataVersion) renderPlan(result);
  });
});
$("#sensitivity-form").addEventListener("submit", (event) => {
  event.preventDefault();
  busy(event.target, async () => {
    assertSavedWeights();
    if (!$("#plan-form").reportValidity()) return;
    const version = dataVersion;
    const result = await api("/plan/sensitivity", {
      method: "POST",
      body: JSON.stringify(planPayload({ factor: $("#sensitivity-factor").value })),
    });
    if (version !== dataVersion) return;
    renderPlan(result.baseline);
    $("#sensitivity-result").innerHTML =
      `<div class="sensitivity-result-grid">${result.scenarios.map((s) => `<div class="scenario ${s.selection_changed ? "changed" : ""}"><strong>${s.change_percent > 0 ? "+" : ""}${s.change_percent}% · ${s.selection_changed ? "Состав изменился" : "Выбор устойчив"}</strong><span>${s.plan.selected.length} ремонтов · ${money(s.plan.spent)}</span><br><span>Суммарный приоритет: ${score(s.plan.total_priority)}</span>${s.selection_changed ? `<br>Добавлены: ${s.added_ids.map((id) => "#" + id).join(", ") || "—"}<br>Исключены: ${s.removed_ids.map((id) => "#" + id).join(", ") || "—"}` : "<br>Тот же набор дефектов в плане."}</div>`).join("")}</div>`;
  });
});
$("#normalize-weights").addEventListener("click", () => {
  try {
    const percentages = normalizePercentages(readWeightPercentages());
    Object.entries(percentages).forEach(([key, v]) => {
      $("#weight-" + key).value = v;
    });
    weightsDirty = true;
    updateWeightTotal();
    invalidatePlan();
    $("#weights-message").textContent = "Веса нормализованы. Примените их к своему сценарию.";
  } catch (error) {
    notice(error.message);
  }
});
$("#weights-form").addEventListener("submit", (event) => {
  event.preventDefault();
  busy(event.target, async () => {
    const percentages = readWeightPercentages();
    if (Object.values(percentages).reduce((a, b) => a + b, 0) !== 100)
      throw new Error("Сумма весов должна быть 100%. Используйте нормализацию.");
    applyScenario(
      Object.fromEntries(Object.entries(percentages).map(([key, v]) => [key, v / 100])),
      "Мой сценарий",
    );
  });
});

async function start() {
  showView(location.hash.slice(1) || "map");
  try {
    await refresh();
    globalWeights = await api("/settings/weights");
    applyScenario(globalWeights, "Общие веса", "global");
    renderSavedScenarios();
  } catch (error) {
    notice(error.message);
    $("#map-count").textContent = "Нет данных";
    $("#urgent-list").innerHTML =
      '<p class="empty">Данные недоступны. Обновите страницу после запуска сервера.</p>';
  }
}

function normalizePercentages(values) {
  const total = Object.values(values).reduce((a, b) => a + b, 0);
  if (!Number.isFinite(total) || total <= 0)
    throw new Error("Хотя бы один вес должен быть больше нуля.");
  const parts = Object.entries(values).map(([key, v]) => ({
    key,
    value: Math.floor((v / total) * 100),
    fraction: ((v / total) * 100) % 1,
  }));
  let remaining = 100 - parts.reduce((sum, p) => sum + p.value, 0);
  [...parts]
    .sort((a, b) => b.fraction - a.fraction)
    .forEach((p) => {
      if (remaining > 0) {
        p.value++;
        remaining--;
      }
    });
  return Object.fromEntries(parts.map((p) => [p.key, p.value]));
}
function validateScenario(weights) {
  if (
    !weights ||
    typeof weights !== "object" ||
    Object.keys(weights).length !== 4 ||
    !Object.keys(factors).every(
      (key) =>
        typeof weights[key] === "number" &&
        Number.isFinite(weights[key]) &&
        weights[key] >= 0 &&
        weights[key] <= 1,
    ) ||
    Math.abs(Object.values(weights).reduce((a, b) => a + b, 0) - 1) > 1e-6
  )
    throw new Error("Некорректные веса сценария.");
  return Object.fromEntries(Object.keys(factors).map((key) => [key, weights[key]]));
}
function applyScenario(weights, name, presetKey = "") {
  drawWeights(validateScenario(weights));
  weightsDirty = false;
  scenarioName = name;
  $$("[data-scenario]").forEach((button) =>
    button.classList.toggle("selected", button.dataset.scenario === presetKey),
  );
  $("#scenario-caption").textContent = `Сценарий: ${name}. Максимум суммарного приоритета.`;
  $("#weights-message").textContent =
    "Применено только к вашим расчётам. Общие настройки не изменены.";
  invalidatePlan();
}
function planPayload(extra = {}) {
  assertSavedWeights();
  return {
    budget: Number($("#budget").value),
    weights: validateScenario(currentWeights),
    ...extra,
  };
}
function updateRequiredOptions() {
  const select = $("#required-defect"),
    previous = select.value,
    budget = Number($("#budget").value);
  const available = defects.filter((d) => ["new", "confirmed"].includes(d.status));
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
function showPlanOnMap(key) {
  const entry = planViews.get(key);
  if (!entry || !entry.plan.selected.length) {
    notice("В этом плане пока нет ремонтов для отображения.");
    return;
  }
  if (!map) {
    notice("Карта пока недоступна.");
    return;
  }
  mapPlan = entry.plan;
  $("#map-plan-title").textContent = entry.title;
  $("#map-plan-caption").textContent =
    `${scenarioName} · ${entry.plan.selected.length} ремонтов · ${money(entry.plan.spent)} из ${money(entry.plan.budget)}`;
  $("#map-plan-banner").hidden = false;
  $("#map-plan-only").checked = true;
  mapKind = "";
  $("#map-status").value = "";
  $$("[data-kind]").forEach((b) => b.classList.toggle("selected", b.dataset.kind === ""));
  showView("map");
  drawMap();
  requestAnimationFrame(() => {
    map.invalidateSize();
    map.fitBounds(L.latLngBounds(entry.plan.selected.map((d) => [d.lat, d.lon])), {
      padding: [35, 35],
      maxZoom: 16,
      animate: false,
    });
  });
  $("#map-plan-banner").scrollIntoView({ block: "start", behavior: "instant" });
}
const signedNumber = (n) => `${n > 0 ? "+" : ""}${number.format(n)}`;
const signedScore = (n) => `${n > 0 ? "+" : ""}${score(Math.abs(n) < 1e-10 ? 0 : n)}`;
function differenceButtons(ids, items, empty) {
  const byId = new Map(items.map((d) => [d.id, d]));
  return ids.length
    ? ids
        .map(
          (id) =>
            `<button class="difference-chip" data-defect="${id}">${types[byId.get(id).defect_type]} #${id} ↗</button>`,
        )
        .join("")
    : `<span class="difference-empty">${empty}</span>`;
}
function renderExperiment(result, targetId, prefix, alternativeTitle, required = false) {
  const a = result.baseline,
    b = result.alternative;
  planViews.set(prefix + "-base", { plan: a, title: "Базовый план" });
  planViews.set(prefix + "-alternative", { plan: b, title: alternativeTitle });
  const unchanged = result.added_ids.length === 0 && result.removed_ids.length === 0;
  const items = [...a.selected, ...b.selected];
  const cards = [
    [a, "БАЗОВЫЙ ПЛАН", prefix + "-base"],
    [b, required ? "С ОБЯЗАТЕЛЬНЫМ РЕМОНТОМ" : "АЛЬТЕРНАТИВНЫЙ БЮДЖЕТ", prefix + "-alternative"],
  ];
  const explanation = required
    ? unchanged
      ? "Этот ремонт уже входит в оптимальный план. Состав не изменился."
      : `Ремонт #${result.required_defect_id} включён. ${Math.abs(result.priority_delta) < 1e-10 ? "Суммарный приоритет сохранён." : `Суммарный приоритет снизился на ${score(Math.max(0, -result.priority_delta))}.`}`
    : unchanged
      ? "Состав ремонтов не изменился. Другой бюджет не всегда означает другой план."
      : "Набор пересобран целиком: увеличение бюджета может приводить к заменам, а не только добавлениям.";
  $(targetId).innerHTML =
    `<div class="experiment-result"><div class="comparison-cards">${cards.map(([plan, label, key]) => `<div class="comparison-plan"><span class="eyebrow">${label}</span><h3>${money(plan.budget)}</h3><div class="comparison-plan-values"><span><strong>${plan.selected.length}</strong> ремонтов</span><span><strong>${score(plan.total_priority)}</strong> приоритет</span></div><p>Расходы ${money(plan.spent)}<br>Остаток ${money(plan.remaining)}</p>${plan.selected.length ? `<button class="text-link" data-map-plan="${key}">На карту <span>↗</span></button>` : ""}</div>`).join("")}</div><div class="comparison-deltas"><span>Ремонтов <strong>${signedNumber(result.repairs_delta)}</strong></span><span>Приоритет <strong>${signedScore(result.priority_delta)}</strong></span><span>Расходы <strong>${signedNumber(result.spent_delta)} ₸</strong></span></div><p class="experiment-explanation">${explanation}</p><div class="difference-section"><h4>${required ? "Включены в альтернативу" : "Добавлены в альтернативу"} <span>${result.added_ids.length}</span></h4><div>${differenceButtons(result.added_ids, items, "Новых ремонтов нет")}</div></div><div class="difference-section removed"><h4>Исключены из базового плана <span>${result.removed_ids.length}</span></h4><div>${differenceButtons(result.removed_ids, items, "Ни один ремонт не исключён")}</div></div>${required ? '<p class="experiment-disclaimer">Это проверка сценария: статусы, бюджет и данные в системе не изменяются.</p>' : ""}</div>`;
}
function readSavedScenarios() {
  try {
    const stored = JSON.parse(localStorage.getItem("road-priority.scenarios.v1") || "[]");
    if (!Array.isArray(stored)) throw new Error("Invalid saved scenarios");
    return stored.slice(0, 8).flatMap((item) => {
      try {
        if (typeof item?.name !== "string" || !item.name.trim()) return [];
        return [{ name: item.name.trim().slice(0, 40), weights: validateScenario(item.weights) }];
      } catch {
        return [];
      }
    });
  } catch {
    $("#scenario-storage-message").textContent =
      "Сохранённые сценарии недоступны. Расчёты продолжат работать.";
    return [];
  }
}
function renderSavedScenarios() {
  const saved = readSavedScenarios();
  $("#saved-scenarios").innerHTML = saved
    .map(
      (item, i) =>
        `<div class="saved-scenario"><button type="button" class="saved-scenario-load" data-load-scenario="${i}">${escapeHtml(item.name)} <span>↗</span></button><button type="button" class="saved-scenario-delete" data-delete-scenario="${i}" aria-label="Удалить сценарий ${escapeHtml(item.name)}">×</button></div>`,
    )
    .join("");
}
function persistScenarios(items) {
  try {
    localStorage.setItem("road-priority.scenarios.v1", JSON.stringify(items));
  } catch {
    throw new Error(
      "Браузер не разрешил сохранение. Сценарий можно использовать до закрытия страницы.",
    );
  }
  renderSavedScenarios();
}
$("#comparison-form").addEventListener("submit", (event) => {
  event.preventDefault();
  busy(event.target, async () => {
    if (!$("#plan-form").reportValidity()) return;
    const version = dataVersion,
      revision = comparisonVersion;
    const result = await api("/plan/compare", {
      method: "POST",
      body: JSON.stringify(
        planPayload({ comparison_budget: Number($("#comparison-budget").value) }),
      ),
    });
    if (version !== dataVersion || revision !== comparisonVersion) return;
    renderPlan(result.baseline);
    renderExperiment(result, "#comparison-result", "comparison", "План с альтернативным бюджетом");
  });
});
$("#comparison-budget").addEventListener("input", () => {
  comparisonVersion++;
  $("#comparison-result").innerHTML = "";
});
$("#required-form").addEventListener("submit", (event) => {
  event.preventDefault();
  busy(event.target, async () => {
    if (!$("#plan-form").reportValidity()) return;
    const version = dataVersion,
      revision = requiredVersion;
    const result = await api("/plan/required", {
      method: "POST",
      body: JSON.stringify(
        planPayload({ required_defect_id: Number($("#required-defect").value) }),
      ),
    });
    if (version !== dataVersion || revision !== requiredVersion) return;
    renderPlan(result.baseline);
    renderExperiment(
      result,
      "#required-result",
      "required",
      `План с обязательным ремонтом #${result.required_defect_id}`,
      true,
    );
  });
});
$("#required-defect").addEventListener("change", () => {
  requiredVersion++;
  $("#required-result").innerHTML = "";
});
$("#map-plan-only").addEventListener("change", drawMap);
$("#clear-map-plan").addEventListener("click", () => {
  mapPlan = null;
  $("#map-plan-banner").hidden = true;
  drawMap();
});
$("#save-personal-scenario").addEventListener("click", () => {
  try {
    assertSavedWeights();
    const name = $("#scenario-name").value.trim();
    if (!name) throw new Error("Введите название сценария перед сохранением.");
    const items = readSavedScenarios(),
      existing = items.findIndex((item) => item.name === name);
    const entry = { name: name.slice(0, 40), weights: validateScenario(currentWeights) };
    if (existing >= 0) items[existing] = entry;
    else {
      if (items.length >= 8)
        throw new Error(
          "Можно сохранить до 8 сценариев. Удалите ненужный или используйте существующее название.",
        );
      items.push(entry);
    }
    persistScenarios(items);
    $("#scenario-storage-message").textContent = "Сценарий сохранён в этом браузере.";
  } catch (error) {
    notice(error.message);
  }
});
document.addEventListener("click", (event) => {
  const onMap = event.target.closest("[data-map-plan]");
  if (onMap) showPlanOnMap(onMap.dataset.mapPlan);
  const choose = event.target.closest("[data-choose-required]");
  if (choose) {
    $("#required-defect").value = choose.dataset.chooseRequired;
    requiredVersion++;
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
        key === "global" ? globalWeights : presets[key].weights,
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

// === ИИ-Сканер ===
let selectedScanFile = null;
const dropzone = $("#dropzone");
const scannerFile = $("#scanner-file");
const btnScan = $("#btn-scan");
const previewBox = $("#preview-box");
const scannerPreviewImg = $("#scanner-preview-img");
const scannerStatus = $("#scanner-status");
const scannerResults = $("#scanner-results");
const scannerDetectedList = $("#scanner-detected-list");
const scannerSaveSection = $("#scanner-save-section");
const btnSaveDetected = $("#btn-save-detected");
const scanSaveMsg = $("#scan-save-msg");

if (dropzone && scannerFile) {
  dropzone.addEventListener("click", (e) => {
    if (e.target.id === "btn-sample-img") return;
    scannerFile.click();
  });
  dropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropzone.style.borderColor = "#2c7055";
    dropzone.style.background = "#f0f4ea";
  });
  dropzone.addEventListener("dragleave", () => {
    dropzone.style.borderColor = "#ccd7ba";
    dropzone.style.background = "#f9faf6";
  });
  dropzone.addEventListener("drop", async (e) => {
    e.preventDefault();
    dropzone.style.borderColor = "#ccd7ba";
    dropzone.style.background = "#f9faf6";

    // 1. Если перетащили локальный файл с компьютера
    if (e.dataTransfer.files && e.dataTransfer.files.length) {
      handleFileSelect(e.dataTransfer.files[0]);
      return;
    }

    // 2. Если перетащили картинку напрямую из браузера / вкладки (HTML / URL)
    const html = e.dataTransfer.getData("text/html");
    const uri = e.dataTransfer.getData("text/uri-list") || e.dataTransfer.getData("text/plain");

    let src = "";
    if (html) {
      const match = html.match(/src=["'](.*?)["']/);
      if (match) src = match[1];
    }
    if (!src && uri && uri.match(/^https?:\/\/.+/)) {
      src = uri;
    }

    if (src) {
      await loadFromUrl(src);
    } else {
      notice(
        "Не удалось получить изображение при перетаскивании. Попробуйте скопировать картинку и нажать Ctrl+V.",
      );
    }
  });

  scannerFile.addEventListener("change", () => {
    if (scannerFile.files.length) handleFileSelect(scannerFile.files[0]);
  });

  // Кнопка загрузки тестового примера
  const btnSample = $("#btn-sample-img");
  if (btnSample) {
    btnSample.addEventListener("click", async (e) => {
      e.stopPropagation();
      // Локальная картинка с ямой прямо с сервера приложения!
      await loadFromUrl("/static/sample_pothole.jpg");
    });
  }

  // Поддержка вставки картинки через Ctrl + V
  window.addEventListener("paste", async (e) => {
    if (activeView !== "scanner") return;
    const items = (e.clipboardData || e.originalEvent.clipboardData).items;
    for (const item of items) {
      if (item.kind === "file" && item.type.startsWith("image/")) {
        const file = item.getAsFile();
        handleFileSelect(file);
        notice("Картинка успешно вставлена из буфера!", true);
        return;
      }
    }
  });
}

async function loadFromUrl(url) {
  try {
    scannerStatus.hidden = false;
    scannerStatus.textContent = "Загрузка изображения по ссылке...";
    const res = await fetch(url);
    if (!res.ok) throw new Error("Не удалось загрузить картинку напрямую");
    const blob = await res.blob();
    const file = new File([blob], "internet_image.jpg", { type: blob.type || "image/jpeg" });
    handleFileSelect(file);
    scannerStatus.hidden = true;
  } catch (err) {
    scannerStatus.hidden = true;
    notice(
      "Сайт-источник заблокировал прямое скачивание (CORS). Скопируйте картинку через 'Копировать изображение' и нажмите Ctrl+V здесь!",
    );
  }
}

function handleFileSelect(file) {
  if (!file.type.startsWith("image/")) {
    notice("Пожалуйста, выберите файл изображения (JPG, PNG)");
    return;
  }
  selectedScanFile = file;
  const reader = new FileReader();
  reader.onload = (e) => {
    scannerPreviewImg.src = e.target.result;
    previewBox.hidden = false;
    btnScan.disabled = false;
    scannerResults.hidden = true;
    scanSaveMsg.textContent = "";
  };
  reader.readAsDataURL(file);
}

if (btnScan) {
  btnScan.addEventListener("click", async () => {
    if (!selectedScanFile) return;
    btnScan.disabled = true;
    scannerStatus.hidden = false;
    scannerResults.hidden = true;
    scannerDetectedList.innerHTML = "";
    scanSaveMsg.textContent = "";

    try {
      const formData = new FormData();
      formData.append("file", selectedScanFile);

      const res = await fetch("/detect/preview", {
        method: "POST",
        body: formData,
      });

      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || "Ошибка распознавания нейросетью");
      }

      const data = await res.json();
      scannerStatus.hidden = true;
      scannerResults.hidden = false;

      if (data.annotated_image) {
        scannerPreviewImg.src = "data:image/jpeg;base64," + data.annotated_image;
      }

      if (!data.defects || data.defects.length === 0) {
        scannerDetectedList.innerHTML = `
          <div style="padding:15px;background:#edf5e6;border:1px solid #cbdfbe;border-radius:6px;color:#42683c;font-size:11px;">
            ✓ Дефектов не обнаружено! Дорожное полотно в норме.
          </div>
        `;
        scannerSaveSection.hidden = true;
      } else {
        scannerDetectedList.innerHTML =
          `
          <div style="margin-bottom:8px;padding:10px 12px;background:#fbede7;border:1px solid #ecc6b7;border-radius:6px;color:#bf6b4c;font-size:11px;font-weight:600;">
            ⚠ Обнаружено дефектов на снимке: ${data.defects.length}
          </div>
        ` +
          data.defects
            .map(
              (d, idx) => `
          <div style="display:flex;align-items:center;justify-content:space-between;padding:12px;border:1px solid var(--line);border-radius:6px;background:#fcfdfa;">
            <div>
              <strong style="font-size:12px;color:var(--ink);">#${idx + 1} · ${types[d.defect_type] || d.defect_type}</strong>
              <small style="display:block;color:var(--muted);font-size:9px;">Уверенность ИИ: ${(d.confidence * 100).toFixed(0)}% · Размер рамки: ${Math.round(d.bbox.width)}×${Math.round(d.bbox.height)} px</small>
            </div>
            <div style="text-align:right;">
              <span class="score-badge ${level(d.severity / 5)}">Опасность: ${d.severity}/5</span>
            </div>
          </div>
        `,
            )
            .join("");
        scannerSaveSection.hidden = false;
      }
    } catch (err) {
      scannerStatus.hidden = true;
      notice(err.message);
    } finally {
      btnScan.disabled = false;
    }
  });
}

if (btnSaveDetected) {
  btnSaveDetected.addEventListener("click", async () => {
    if (!selectedScanFile) return;
    btnSaveDetected.disabled = true;
    scanSaveMsg.textContent = "Сохранение дефекта в базу...";

    try {
      const lat = parseFloat($("#scan-lat").value);
      const lon = parseFloat($("#scan-lon").value);

      const formData = new FormData();
      formData.append("file", selectedScanFile);
      formData.append("lat", lat);
      formData.append("lon", lon);
      formData.append("road_class", "local");

      const res = await fetch("/detect", {
        method: "POST",
        body: formData,
      });

      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || "Не удалось сохранить");
      }

      scanSaveMsg.textContent = "✓ Дефект успешно внесен в базу и отображается на карте!";
      scanSaveMsg.style.color = "var(--green)";

      // Обновляем данные карты и счетчиков
      setTimeout(() => {
        loadData();
      }, 1000);
    } catch (err) {
      scanSaveMsg.textContent = "Ошибка: " + err.message;
      scanSaveMsg.style.color = "var(--red)";
    } finally {
      btnSaveDetected.disabled = false;
    }
  });
}

start();
