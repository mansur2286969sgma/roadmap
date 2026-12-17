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
let adminRequired = false;
const ADMIN_TOKEN_KEY = "road-priority.admin-token";
function adminToken() {
  try {
    return localStorage.getItem(ADMIN_TOKEN_KEY) || "";
  } catch {
    return "";
  }
}
let mapLayer = "points",
  heatLayer = null,
  analyticsData = null,
  tableSort = { key: "priority", direction: -1 };
const VIEW_TITLES = {
  map: "Карта города",
  scanner: "ИИ-Сканер дорог",
  report: "Сообщить о дефекте",
  priorities: "Приоритеты",
  planner: "Планировщик бюджета",
  analytics: "Аналитика",
};

async function api(path, options = {}) {
  let response;
  try {
    response = await fetch(path, {
      ...options,
      headers: {
        "Content-Type": "application/json",
        ...(adminToken() ? { "X-Admin-Token": adminToken() } : {}),
        ...options.headers,
      },
    });
  } catch {
    throw new Error("Нет связи с сервером. Проверьте, запущен ли Docker, и обновите страницу.");
  }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = body.detail;
    const error = new Error(
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? "Проверьте введённые значения. Координаты, серьёзность и бюджет должны быть в допустимых пределах."
          : "Не удалось выполнить запрос. Попробуйте ещё раз.",
    );
    error.status = response.status;
    throw error;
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
  $("#crumb").textContent = VIEW_TITLES[name];
  document.title = `${VIEW_TITLES[name]} — Road Priority`;
  if (location.hash !== "#" + name) history.replaceState(null, "", "#" + name);
  if (changed) window.scrollTo({ top: 0, behavior: "instant" });
  if (name === "map" && map) requestAnimationFrame(() => map.invalidateSize());
  if (name === "report") initReportMap();
  if (name === "scanner") initScanMap();
  if (name === "analytics") loadAnalytics();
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
    ? '<span>План ремонтов</span><span><i class="dot low"></i>Выбранные</span><span><i class="dot muted-dot"></i>Остальные</span><span class="map-hint">Нажмите на точку для объяснения</span>'
    : mapLayer === "heat"
      ? '<span>Плотность</span><span class="heat-legend" aria-hidden="true"></span><span>от низкой к высокой, с учётом приоритета</span><span class="map-hint">Открытые дефекты</span>'
      : '<span>Приоритет</span><span><i class="dot low"></i>Низкий</span><span><i class="dot medium"></i>Средний</span><span><i class="dot high"></i>Высокий</span><span class="map-hint">Нажмите на точку для объяснения</span>';
  if (!markerLayer) return;
  markerLayer.clearLayers();
  drawHeat(visible);
  if (mapLayer === "heat" && !planIds) return;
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

function tableRows() {
  const kind = $("#table-kind").value,
    status = $("#table-status").value;
  const query = $("#table-search").value.trim().replace(/^#/, "");
  const { key, direction } = tableSort;
  return defects
    .filter(
      (d) =>
        (!kind || d.defect_type === kind) &&
        (!status || d.status === status) &&
        (!query || String(d.id).startsWith(query)),
    )
    .sort((a, b) => direction * (a[key] - b[key]) || b.priority - a.priority || a.id - b.id);
}
function drawTable() {
  const visible = tableRows();
  $("#table-count").textContent = visible.length;
  $$("[data-sort]").forEach((button) => {
    const active = button.dataset.sort === tableSort.key;
    button
      .closest("th")
      .setAttribute(
        "aria-sort",
        active ? (tableSort.direction < 0 ? "descending" : "ascending") : "none",
      );
    button.dataset.direction = active ? (tableSort.direction < 0 ? "↓" : "↑") : "";
  });
  const params = new URLSearchParams();
  if ($("#table-kind").value) params.set("defect_type", $("#table-kind").value);
  if ($("#table-status").value) params.set("status", $("#table-status").value);
  $("#export-csv").href = `/defects/export.csv${params.size ? "?" + params : ""}`;
  $("#priority-table").innerHTML = visible.length
    ? visible
        .map(
          (d) =>
            `<tr><td><strong>${types[d.defect_type]} <span class="muted">#${d.id}</span></strong><small>${locationText(d)} · ${roads[d.road_class]}</small></td><td>${badge(d)}</td><td><span class="severity-dots" aria-label="${d.max_severity} из 5">${"●".repeat(d.max_severity)}<span class="severity-rest">${"●".repeat(5 - d.max_severity)}</span></span></td><td>${d.confirmations_count}</td><td>${money(d.estimated_cost)}</td><td><span class="status-badge ${d.status}">${statuses[d.status]}</span></td><td><button class="row-detail" data-defect="${d.id}" aria-label="Открыть дефект ${d.id}">↗</button></td></tr>`,
        )
        .join("")
    : '<tr><td colspan="7" class="empty">По выбранным фильтрам дефектов нет.</td></tr>';
}
async function refresh() {
  const [stats, items] = await Promise.all([api("/stats"), api("/defects")]);
  defects = items;
  adminRequired = Boolean(stats.admin_required);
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
  analyticsData = null;
  if (activeView === "analytics") loadAnalytics();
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
      )}<p class="detail-caption">${snapshot ? `Сценарий: ${escapeHtml(scenarioName)}. ` : "Общие веса. "}Вклад = нормализованный фактор × вес. Сумма вкладов: ${score(d.priority)} из 1.<br>Первое сообщение: ${new Date(d.first_reported_at).toLocaleDateString("ru-RU")}. Стоимость демонстрационная.</p>${nextStatus[d.status] && adminRequired && !adminToken() ? '<p class="detail-caption admin-note">🔒 Демо-версия: смена статуса доступна администратору.</p>' : ""}${nextStatus[d.status] ? `<form class="detail-status-form" id="status-form"><label>Следующий статус<select name="status"><option value="${nextStatus[d.status]}">${statuses[nextStatus[d.status]]}</option></select></label><button type="submit" class="button primary">Обновить</button></form>` : '<p class="detail-caption">Дефект устранён. Новое сообщение создаст новый дефект.</p>'}<ul class="history-list">${d.status_history.map((h) => `<li>${new Date(h.changed_at).toLocaleString("ru-RU")} · ${statuses[h.old_status]} → ${statuses[h.new_status]}</li>`).join("")}</ul>`;
    const form = $("#status-form");
    if (form)
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        busy(form, async () => {
          const request = () =>
            api(`/defects/${id}/status`, {
              method: "PATCH",
              body: JSON.stringify({ status: form.elements.status.value }),
            });
          try {
            await request();
          } catch (error) {
            if (error.status !== 401 || !askAdminToken()) throw error;
            await request();
          }
          invalidatePlan();
          await refresh();
          await openDefect(id);
        });
      });
  } catch (error) {
    body.innerHTML = `<p class="error-text">${escapeHtml(error.message)}</p>`;
  }
}
function askAdminToken() {
  const token = prompt("Статусы в демо-версии меняет администратор. Введите токен:");
  if (!token) return false;
  try {
    localStorage.setItem(ADMIN_TOKEN_KEY, token.trim());
  } catch {
    notice("Браузер не разрешил сохранить токен.");
    return false;
  }
  return true;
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
  target.innerHTML = `<div class="plan-metrics"><div class="plan-metric">Ремонтов в плане<strong>${plan.selected.length}</strong></div><div class="plan-metric">Расходы<strong>${money(plan.spent)}</strong></div><div class="plan-metric">Суммарный приоритет<strong>${score(plan.total_priority)}</strong></div></div><article class="card"><div class="plan-summary"><div><h2>Рекомендуемый план</h2><small class="plan-scenario-label">${escapeHtml(scenarioName)} · остаток ${money(plan.remaining)}</small></div>${plan.selected.length ? '<div class="plan-actions"><button class="button secondary compact-button" data-plan-csv="main"><svg><use href="#i-download"/></svg>CSV</button><button class="button secondary compact-button" data-map-plan="main">Показать на карте ↗</button></div>' : ""}</div><div class="budget-progress" aria-label="Использовано ${Math.round(usage)}% бюджета"><div style="width:${usage}%"></div></div>${plan.selected.length ? renderRepairList(plan.selected) : '<p class="empty">При этом бюджете нет подходящих ремонтов.</p>'}<details class="rejected-details"><summary>Почему остальные не вошли? <span class="count-pill">${plan.rejected.length}</span></summary>${plan.rejected.map((r) => `<div class="rejected-row"><span><button class="defect-text-button" data-defect="${r.defect.id}">${types[r.defect.defect_type]} #${r.defect.id}</button><small>${money(r.defect.estimated_cost)}</small></span><span>${escapeHtml(r.reason)}${["new", "confirmed"].includes(r.defect.status) && r.defect.estimated_cost <= plan.budget ? `<button class="required-link" data-choose-required="${r.defect.id}">А если включить? →</button>` : ""}</span></div>`).join("")}</details></article>`;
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
$("#table-search").addEventListener("input", drawTable);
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

// === Вид карты: точки или тепловая карта ===
function drawHeat(visible) {
  if (!map || !L.heatLayer) return;
  const show = mapLayer === "heat" && !mapPlan;
  if (!show) {
    if (heatLayer) heatLayer.remove();
    return;
  }
  const points = visible
    .filter((d) => d.status === "new" || d.status === "confirmed")
    .map((d) => [d.lat, d.lon, 0.35 + d.priority * 0.65]);
  if (!heatLayer) {
    heatLayer = L.heatLayer(points, {
      radius: 30,
      blur: 24,
      maxZoom: 16,
      minOpacity: 0.25,
      gradient: { 0.25: "#52866a", 0.55: "#d6a052", 0.85: "#ca6651", 1: "#9e3b2c" },
    });
  } else heatLayer.setLatLngs(points);
  if (!map.hasLayer(heatLayer)) heatLayer.addTo(map);
}
function setMapLayer(layer) {
  mapLayer = layer;
  $$("[data-layer]").forEach((button) => {
    const active = button.dataset.layer === layer;
    button.classList.toggle("selected", active);
    button.setAttribute("aria-pressed", String(active));
  });
  drawMap();
}

// === Тема оформления ===
function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  $("#theme-toggle").setAttribute("aria-pressed", String(theme === "dark"));
  $('meta[name="theme-color"]').content = theme === "dark" ? "#0d1714" : "#12251f";
}
$("#theme-toggle").addEventListener("click", () => {
  const theme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  applyTheme(theme);
  try {
    localStorage.setItem("road-priority.theme", theme);
  } catch {
    // Тема будет действовать до перезагрузки страницы.
  }
});
applyTheme(document.documentElement.dataset.theme === "dark" ? "dark" : "light");

// === Экспорт плана в CSV ===
function downloadCsv(filename, header, rows) {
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
function exportPlan(key) {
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

// === Аналитика ===
const tooltip = Object.assign(document.createElement("div"), {
  className: "chart-tooltip",
  role: "tooltip",
  hidden: true,
});
document.body.append(tooltip);
document.addEventListener("pointerover", (event) => {
  const target = event.target.closest("[data-tip]");
  if (!target) {
    tooltip.hidden = true;
    return;
  }
  tooltip.innerHTML = target.dataset.tip;
  tooltip.hidden = false;
  const box = target.getBoundingClientRect();
  const left = Math.min(
    window.innerWidth - tooltip.offsetWidth - 8,
    Math.max(8, box.left + box.width / 2 - tooltip.offsetWidth / 2),
  );
  tooltip.style.left = `${left + window.scrollX}px`;
  tooltip.style.top = `${box.top + window.scrollY - tooltip.offsetHeight - 8}px`;
});
const percent = (n) => `${Math.round(n * 100)}%`;
const shortDate = (iso) =>
  new Date(iso + "T00:00:00").toLocaleDateString("ru-RU", { day: "numeric", month: "short" });

async function loadAnalytics() {
  if (analyticsData) return renderAnalytics(analyticsData);
  try {
    analyticsData = await api("/analytics");
    renderAnalytics(analyticsData);
  } catch (error) {
    $("#analytics-kpis").innerHTML = `<p class="error-text">${escapeHtml(error.message)}</p>`;
  }
}
function kpi(label, value, caption, tone = "") {
  return `<article class="stat-card"><span>${label}</span><strong class="${tone}">${value}</strong><small>${caption}</small></article>`;
}
function columnChart(items, { label, value, tip, color = () => "", axis }) {
  const max = Math.max(1, ...items.map(value));
  const bars = items
    .map((item) => {
      const v = value(item);
      return `<div class="column" data-tip="${tip(item)}" aria-label="${label(item)}: ${v}"><span class="column-value">${v || ""}</span><span class="column-bar ${color(item)}" style="height:${(v / max) * 100}%"></span></div>`;
    })
    .join("");
  return `<div class="column-chart" role="img">${bars}</div><div class="column-axis">${axis}</div>`;
}
function barList(rows) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return `<div class="bar-list">${rows
    .map(
      (r) =>
        `<div class="bar-row" data-tip="${r.tip}"><div class="bar-label"><span>${r.label}</span><strong>${r.valueText ?? number.format(r.value)}</strong></div><div class="bar-track"><span class="${r.tone || ""}" style="width:${(r.value / max) * 100}%"></span></div>${r.note ? `<small>${r.note}</small>` : ""}</div>`,
    )
    .join("")}</div>`;
}
function renderAnalytics(a) {
  $("#analytics-kpis").innerHTML = [
    kpi(
      "Открытых дефектов",
      number.format(a.open_count),
      `из ${number.format(a.defects_count)} в реестре`,
    ),
    kpi("Стоимость очереди", money(a.backlog_cost), "Оценка ремонта всех открытых", "orange-text"),
    kpi(
      "Средний приоритет",
      score(a.avg_open_priority),
      `Высокий у ${a.by_level.high} из ${a.open_count} открытых`,
    ),
    kpi("Устранено", percent(a.fixed_share), `${a.fixed_count} дефектов закрыто`, "green-text"),
  ].join("");

  const weeks = a.weekly_reports;
  const total = weeks.reduce((sum, w) => sum + w.reports, 0);
  $("#weekly-total").textContent = `${number.format(total)} за 12 недель`;
  $("#chart-weekly").innerHTML = columnChart(weeks, {
    label: (w) => `Неделя с ${shortDate(w.week_start)}`,
    value: (w) => w.reports,
    tip: (w) => `<strong>${w.reports}</strong> сообщ.<br>неделя с ${shortDate(w.week_start)}`,
    axis: `<span>${shortDate(weeks[0].week_start)}</span><span>${shortDate(weeks.at(-1).week_start)}</span>`,
  });

  $("#chart-histogram").innerHTML =
    columnChart(a.priority_histogram, {
      label: (b) => `Приоритет ${score(b.from)}–${score(b.to)}`,
      value: (b) => b.count,
      tip: (b) =>
        `<strong>${b.count}</strong> дефектов<br>приоритет ${score(b.from)}–${score(b.to)}`,
      color: (b) => level(b.from + 0.001),
      axis: "<span>0</span><span>0,5</span><span>1</span>",
    }) +
    `<div class="chart-legend"><span><i class="dot low"></i>Низкий · ${a.by_level.low}</span><span><i class="dot medium"></i>Средний · ${a.by_level.medium}</span><span><i class="dot high"></i>Высокий · ${a.by_level.high}</span></div>`;

  $("#chart-types").innerHTML = barList(
    Object.entries(a.by_type)
      .sort((x, y) => y[1].open - x[1].open)
      .map(([key, t]) => ({
        label: types[key],
        value: t.open,
        note: `Открыто ${t.open} из ${t.total} · ремонт ${money(t.backlog_cost)}`,
        tip: `<strong>${types[key]}</strong><br>${t.open} открыто · ${money(t.backlog_cost)}`,
      })),
  );
  $("#chart-status").innerHTML = barList(
    Object.entries(a.by_status).map(([key, count]) => ({
      label: `<span class="status-badge ${key}">${statuses[key]}</span>`,
      value: count,
      tone: key === "fixed" ? "bar-muted" : "",
      tip: `<strong>${statuses[key]}</strong><br>${count} дефектов`,
    })),
  );
  $("#chart-roads").innerHTML = barList(
    Object.entries(a.by_road_class).map(([key, r]) => ({
      label: roads[key],
      value: r.open,
      note: `Средний приоритет ${score(r.avg_priority)}`,
      tip: `<strong>${roads[key]}</strong><br>${r.open} открыто · средний балл ${score(r.avg_priority)}`,
    })),
  );
}

// === ИИ-Сканер ===
const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;
const SCAN_TYPES = ["image/jpeg", "image/png", "image/webp"];
let selectedScanFile = null,
  scanDefects = [],
  scanMap = null,
  scanMarker = null,
  previewUrl = null;
const dropzone = $("#dropzone");
const scannerFile = $("#scanner-file");

async function apiForm(path, formData) {
  let response;
  try {
    response = await fetch(path, { method: "POST", body: formData });
  } catch {
    throw new Error("Нет связи с сервером. Проверьте, запущен ли Docker, и обновите страницу.");
  }
  const body = await response.json().catch(() => ({}));
  if (!response.ok)
    throw new Error(
      typeof body.detail === "string" ? body.detail : "Ошибка распознавания. Попробуйте ещё раз.",
    );
  return body;
}
function setDragState(active) {
  dropzone.classList.toggle("dragover", active);
}
function handleFileSelect(file) {
  if (!file || !SCAN_TYPES.includes(file.type)) {
    notice("Выберите изображение JPG, PNG или WebP.");
    return;
  }
  if (file.size > MAX_UPLOAD_BYTES) {
    notice("Изображение больше 10 МБ. Уменьшите размер и попробуйте снова.");
    return;
  }
  selectedScanFile = file;
  scanDefects = [];
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  previewUrl = URL.createObjectURL(file);
  $("#scanner-preview-img").src = previewUrl;
  $("#preview-caption").textContent = `${file.name} · ${(file.size / 1024 / 1024).toFixed(2)} МБ`;
  $("#preview-box").hidden = false;
  $("#btn-scan").disabled = false;
  $("#scanner-results").hidden = true;
  $("#scan-save-msg").textContent = "";
}
async function loadFromUrl(url) {
  const status = $("#scanner-status");
  status.hidden = false;
  status.textContent = "Загружаем изображение…";
  try {
    const response = await fetch(url);
    if (!response.ok) throw new Error();
    const blob = await response.blob();
    handleFileSelect(
      new File([blob], url.split("/").pop() || "image.jpg", { type: blob.type || "image/jpeg" }),
    );
  } catch {
    notice(
      "Сайт-источник не разрешает скачивание картинки. Скопируйте изображение и нажмите здесь Ctrl+V.",
    );
  } finally {
    status.hidden = true;
  }
}
dropzone.addEventListener("click", (event) => {
  if (!event.target.closest("#btn-sample-img")) scannerFile.click();
});
dropzone.addEventListener("keydown", (event) => {
  if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    scannerFile.click();
  }
});
dropzone.addEventListener("dragover", (event) => {
  event.preventDefault();
  setDragState(true);
});
dropzone.addEventListener("dragleave", () => setDragState(false));
dropzone.addEventListener("drop", async (event) => {
  event.preventDefault();
  setDragState(false);
  if (event.dataTransfer.files.length) return handleFileSelect(event.dataTransfer.files[0]);
  const html = event.dataTransfer.getData("text/html");
  const uri =
    event.dataTransfer.getData("text/uri-list") || event.dataTransfer.getData("text/plain");
  const src = html.match(/src=["'](.*?)["']/)?.[1] || (/^https?:\/\//.test(uri) ? uri : "");
  if (src) await loadFromUrl(src);
  else notice("Не удалось получить изображение. Скопируйте картинку и нажмите Ctrl+V.");
});
scannerFile.addEventListener("change", () => handleFileSelect(scannerFile.files[0]));
$("#btn-sample-img").addEventListener("click", () => loadFromUrl("/static/sample_pothole.jpg"));
window.addEventListener("paste", (event) => {
  if (activeView !== "scanner") return;
  const item = [...(event.clipboardData?.items || [])].find(
    (i) => i.kind === "file" && i.type.startsWith("image/"),
  );
  if (item) {
    handleFileSelect(item.getAsFile());
    notice("Картинка вставлена из буфера обмена.", true);
  }
});

function renderDetections() {
  const list = $("#scanner-detected-list");
  if (!scanDefects.length) {
    list.innerHTML =
      '<div class="scan-banner ok">✓ Дефектов не обнаружено. Дорожное полотно в норме.</div>';
    $("#scanner-save-section").hidden = true;
    return;
  }
  list.innerHTML =
    `<div class="scan-banner warn">⚠ Найдено дефектов: ${scanDefects.length}</div>` +
    scanDefects
      .map(
        (d, i) =>
          `<div class="detected-item"><div><strong>#${i + 1} · ${types[d.defect_type] || escapeHtml(d.defect_type)}</strong><small>Уверенность ${Math.round(d.confidence * 100)}% · рамка ${Math.round(d.bbox.width)}×${Math.round(d.bbox.height)} px</small><div class="confidence-bar"><span style="width:${Math.round(d.confidence * 100)}%"></span></div></div><span class="score-badge ${level(d.severity / 5)}">${d.severity}/5</span></div>`,
      )
      .join("");
  $("#scanner-save-section").hidden = false;
  initScanMap();
}
function initScanMap() {
  if (!window.L || !map || $("#scanner-save-section").hidden) return;
  if (!scanMap) {
    scanMap = L.map("scan-map").setView(map.getCenter(), 13);
    addTiles(scanMap);
    scanMap.on("click", (event) => setScanPoint(event.latlng.lat, event.latlng.lng));
    const center = map.getCenter();
    setScanPoint(center.lat, center.lng);
  }
  requestAnimationFrame(() => scanMap.invalidateSize());
}
function setScanPoint(lat, lon, pan = false) {
  $("#scan-lat").value = lat.toFixed(6);
  $("#scan-lon").value = lon.toFixed(6);
  if (!scanMap) return;
  if (scanMarker) scanMarker.setLatLng([lat, lon]);
  else
    scanMarker = L.marker([lat, lon], {
      icon: L.divIcon({ className: "report-pin", iconSize: [18, 18], iconAnchor: [9, 9] }),
    }).addTo(scanMap);
  if (pan) scanMap.setView([lat, lon], 16);
}
[$("#scan-lat"), $("#scan-lon")].forEach((input) =>
  input.addEventListener("change", () => {
    const lat = Number($("#scan-lat").value),
      lon = Number($("#scan-lon").value);
    if (Math.abs(lat) <= 90 && Math.abs(lon) <= 180) setScanPoint(lat, lon, true);
  }),
);
$("#btn-geolocate").addEventListener("click", () => {
  if (!navigator.geolocation) return notice("Браузер не поддерживает геолокацию.");
  navigator.geolocation.getCurrentPosition(
    (position) => setScanPoint(position.coords.latitude, position.coords.longitude, true),
    () => notice("Не удалось определить местоположение. Отметьте точку на карте."),
    { enableHighAccuracy: true, timeout: 10000 },
  );
});
$("#btn-scan").addEventListener("click", async () => {
  if (!selectedScanFile) return;
  const button = $("#btn-scan");
  button.disabled = true;
  $("#scanner-status").textContent = "Анализ через Roboflow API…";
  $("#scanner-status").hidden = false;
  $("#scanner-results").hidden = true;
  $("#scan-save-msg").textContent = "";
  try {
    const formData = new FormData();
    formData.append("file", selectedScanFile);
    const data = await apiForm("/detect/preview", formData);
    if (data.annotated_image)
      $("#scanner-preview-img").src = "data:image/jpeg;base64," + data.annotated_image;
    scanDefects = data.defects || [];
    $("#scanner-results").hidden = false;
    renderDetections();
  } catch (error) {
    notice(error.message);
  } finally {
    $("#scanner-status").hidden = true;
    button.disabled = false;
  }
});
$("#btn-save-detected").addEventListener("click", async () => {
  const button = $("#btn-save-detected"),
    message = $("#scan-save-msg");
  const lat = Number($("#scan-lat").value),
    lon = Number($("#scan-lon").value);
  if (!$("#scan-lat").value || !$("#scan-lon").value || Math.abs(lat) > 90 || Math.abs(lon) > 180)
    return notice("Отметьте место съёмки на карте или введите координаты.");
  button.disabled = true;
  message.className = "form-result";
  message.textContent = "Сохраняем…";
  try {
    const saved = [];
    for (const d of scanDefects) {
      saved.push(
        await api("/reports", {
          method: "POST",
          body: JSON.stringify({
            lat,
            lon,
            defect_type: d.defect_type,
            severity: d.severity,
            road_class: $("#scan-road-class").value,
            description: `ИИ-сканер: уверенность ${Math.round(d.confidence * 100)}%`,
          }),
        }),
      );
    }
    const ids = [...new Set(saved.map((r) => r.defect_id))];
    message.classList.add("success");
    message.innerHTML = `✓ Сохранено сообщений: ${saved.length}. ${ids.map((id) => `<button class="defect-text-button" data-defect="${id}">Дефект #${id} ↗</button>`).join(" ")}`;
    invalidatePlan();
    await refresh();
  } catch (error) {
    message.classList.add("error-text");
    message.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

document.addEventListener("click", (event) => {
  const layer = event.target.closest("[data-layer]");
  if (layer) setMapLayer(layer.dataset.layer);
  const sort = event.target.closest("[data-sort]");
  if (sort) {
    const key = sort.dataset.sort;
    tableSort = { key, direction: tableSort.key === key ? -tableSort.direction : -1 };
    drawTable();
  }
  const csv = event.target.closest("[data-plan-csv]");
  if (csv) exportPlan(csv.dataset.planCsv);
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") tooltip.hidden = true;
});

start();
