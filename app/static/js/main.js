/** Entry point: routing between views, data refresh and global click handling. */
import { tr } from "./core/i18n.js";
import { api } from "./core/api.js";
import { $, $$ } from "./core/dom.js";
import { badge, number, types } from "./core/format.js";
import { state } from "./core/state.js";
import { notice } from "./core/ui.js";
import { drawAbout } from "./views/about.js";
import { loadAnalytics } from "./views/analytics.js";
import { openDefect } from "./views/defect.js";
import { drawMap, focusZone, initMap, setMapLayer } from "./views/map.js";
import { exportPlan, invalidatePlan, updateRequiredOptions } from "./views/planner.js";
import { drawTable } from "./views/priorities.js";
import { drawRepair } from "./views/repair.js";
import { initReportMap } from "./views/report.js";
import { applyScenario, renderSavedScenarios } from "./views/scenarios.js";
import { loadTrack } from "./views/track.js";
import "./views/experiments.js";
import "./theme.js";

export const VIEW_TITLES = {
  map: "Карта города",
  report: "Сообщить о дефекте",
  priorities: "Приоритеты",
  planner: "Планировщик бюджета",
  analytics: "Аналитика",
  track: "Моё сообщение",
  about: "О проекте",
};
const ALIASES = { scanner: "report" };

export function showView(route) {
  let [name, param = ""] = String(route || "").split("/");
  name = ALIASES[name] || name;
  if (name === "defect" && Number(param)) openDefect(Number(param)); // a link from an appeal
  if (!$("#view-" + name) || (name === "track" && !param)) name = "map";
  const hash = name === "track" ? `#track/${param}` : "#" + name;
  const changed = name !== state.activeView;
  state.activeView = name;
  $$(".view").forEach((el) => el.classList.toggle("active", el.id === "view-" + name));
  $$(".nav-item").forEach((el) => {
    el.classList.toggle("active", el.dataset.view === name);
    el.setAttribute("aria-current", el.dataset.view === name ? "page" : "false");
  });
  $("#crumb").textContent = VIEW_TITLES[name];
  document.title = `${tr(VIEW_TITLES[name])} — Road Priority`;
  if (location.hash !== hash) history.replaceState(null, "", hash);
  if (changed) window.scrollTo({ top: 0, behavior: "instant" });
  if (name === "map" && state.map) requestAnimationFrame(() => state.map.invalidateSize());
  if (name === "report") initReportMap();
  if (name === "track") loadTrack(decodeURIComponent(param));
  if (name === "analytics") loadAnalytics();
}

/** Reload the data; `state.refreshing` lets others wait until the map is up to date. */
export function refresh() {
  state.refreshing = loadAndDraw();
  return state.refreshing;
}

async function loadAndDraw() {
  const [stats, items, condition] = await Promise.all([
    api("/stats"),
    api("/defects"),
    api("/road-condition"),
  ]);
  state.defects = items;
  state.condition = condition;
  state.adminRequired = Boolean(stats.admin_required);
  document.documentElement.classList.toggle("no-synthetic", !stats.synthetic_data_present);
  $("#stat-reports").textContent = number.format(stats.reports_count);
  $("#stat-defects").textContent = number.format(stats.defects_count);
  $("#stat-high").textContent = state.defects.filter(
    (d) => d.priority >= 0.65 && d.status !== "fixed",
  ).length;
  $("#stat-fixed").textContent = stats.by_status.fixed || 0;
  $("#stat-fixed-share").textContent = stats.defects_count
    ? `${Math.round(((stats.by_status.fixed || 0) / stats.defects_count) * 100)}% от всех дефектов`
    : "История решений сохраняется";
  $("#stat-dedup").textContent =
    `${number.format(Math.max(0, stats.reports_count - stats.defects_count))} повторных сообщений объединено`;
  $("#nav-count").textContent = state.defects.filter((d) =>
    ["new", "confirmed"].includes(d.status),
  ).length;
  $("#urgent-list").innerHTML =
    stats.top_10
      .slice(0, 4)
      .map(
        (d, i) =>
          `<button class="urgent-item" data-defect="${d.id}"><span class="urgent-rank">${String(i + 1).padStart(2, "0")}</span><span><strong>${types[d.defect_type]} #${d.id}</strong><small>${d.confirmations_count} сообщ. · серьёзность ${d.max_severity}/5</small></span><span class="urgent-score">${badge(d)}</span></button>`,
      )
      .join("") ||
    (state.defects.length
      ? '<p class="empty">Открытых дефектов нет — всё отремонтировано.</p>'
      : '<p class="empty">Пока ни одного сообщения.<br /><a href="#report">Сообщить о первом дефекте →</a></p>');
  drawRepair(stats.latest_repair);
  if (!state.map) initMap(stats.map);
  drawMap();
  drawTable();
  drawAbout();
  updateRequiredOptions();
  if (state.activeView === "report") initReportMap();
  state.analyticsData = null;
  if (state.activeView === "analytics") loadAnalytics();
}

document.addEventListener("click", (event) => {
  const nav = event.target.closest("[data-view],[data-go]");
  if (nav) showView(nav.dataset.view || nav.dataset.go);
  const detail = event.target.closest("[data-defect]");
  if (detail) openDefect(Number(detail.dataset.defect));
  const kind = event.target.closest("[data-kind]");
  if (kind) {
    state.mapKind = kind.dataset.kind;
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

export async function start() {
  showView(location.hash.slice(1) || "map");
  try {
    await refresh();
    state.globalWeights = await api("/settings/weights");
    applyScenario(state.globalWeights, "Общие веса", "global");
    renderSavedScenarios();
  } catch (error) {
    notice(error.message);
    $("#map-count").textContent = "Нет данных";
    $("#urgent-list").innerHTML =
      '<p class="empty">Данные недоступны. Обновите страницу после запуска сервера.</p>';
  }
}

document.addEventListener("click", (event) => {
  const layer = event.target.closest("[data-layer]");
  if (layer) setMapLayer(layer.dataset.layer);
  const zone = event.target.closest("[data-zone]");
  if (zone) focusZone(Number(zone.dataset.zone));
  const sort = event.target.closest("[data-sort]");
  if (sort) {
    const key = sort.dataset.sort;
    state.tableSort = {
      key,
      direction: state.tableSort.key === key ? -state.tableSort.direction : -1,
    };
    drawTable();
  }
  const csv = event.target.closest("[data-plan-csv]");
  if (csv) exportPlan(csv.dataset.planCsv);
});

start();
