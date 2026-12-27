/** City map: markers, heatmap layer and plan overlay. */
import { $, $$ } from "../core/dom.js";
import { badge, factors, level, number, roads, score, statuses, types } from "../core/format.js";
import { state } from "../core/state.js";
import { notice } from "../core/ui.js";
import { showView } from "../main.js";
import { openDefect } from "./defect.js";

let markerLayer = undefined;
const markersById = new Map();

let mapLayer = "points";

let heatLayer = null;

export function initMap(config) {
  if (!window.L) {
    notice("Не удалось загрузить библиотеку карты. Таблица и планировщик доступны.");
    return;
  }
  state.map = L.map("map", { zoomControl: false }).setView([config.lat, config.lon], 13);
  L.control.zoom({ position: "bottomright" }).addTo(state.map);
  const tiles = addTiles(state.map);
  tiles.on("tileerror", () => {
    $("#tile-warning").hidden = false;
  });
  markerLayer = L.layerGroup().addTo(state.map);
}

export function addTiles(target) {
  return L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution:
      '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors',
  }).addTo(target);
}

export function drawMap() {
  const planIds = state.mapPlan ? new Set(state.mapPlan.selected.map((d) => d.id)) : null;
  let visible = state.defects.filter(
    (d) =>
      (!state.mapKind || d.defect_type === state.mapKind) &&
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
  markersById.clear();
  drawHeat(visible);
  if (mapLayer === "heat" && !planIds) return;
  const overrides = new Map(
    state.mapPlan
      ? [...state.mapPlan.selected, ...state.mapPlan.rejected.map((r) => r.defect)].map((d) => [
          d.id,
          d,
        ])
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
      markersById.set(d.id, marker);
      const popup = document.createElement("div");
      popup.innerHTML = `<div class="popup-header"><strong>${types[d.defect_type]} #${d.id}</strong>${badge(d)}</div><div class="popup-subtitle">${roads[d.road_class]} · ${statuses[d.status]}${chosen ? " · В выбранном плане" : ""}</div>${Object.entries(
        d.explanation,
      )
        .map(
          ([key, part]) =>
            `<div class="popup-factor"><span>${factors[key]}</span><strong>+${score(part.contribution)}</strong></div>`,
        )
        .join(
          "",
        )}<div class="popup-subtitle">Опасность типа ×${score(d.type_danger)} уже учтена</div><button class="popup-button">Объяснение и статус →</button>`;
      popup.querySelector("button").addEventListener("click", () => openDefect(d.id));
      const label = `${chosen ? "В плане · " : ""}${types[d.defect_type]} #${d.id} · ${score(d.priority)}`;
      if (d.cover_photo)
        popup.insertAdjacentHTML(
          "afterbegin",
          `<img class="popup-photo" src="${d.cover_photo}" alt="Фото дефекта #${d.id}" loading="lazy" />`,
        );
      marker
        .bindPopup(popup)
        .bindTooltip(
          d.cover_photo
            ? `<img class="tooltip-photo" src="${d.cover_photo}" alt="" /><span>📷 ${label}</span>`
            : label,
          { direction: "top", className: d.cover_photo ? "photo-tooltip" : "", offset: [0, -6] },
        );
    });
}

$("#map-status").addEventListener("change", drawMap);

$("#map-plan-only").addEventListener("change", drawMap);

$("#clear-map-plan").addEventListener("click", () => {
  state.mapPlan = null;
  $("#map-plan-banner").hidden = true;
  drawMap();
});

export function drawHeat(visible) {
  if (!state.map || !L.heatLayer) return;
  const show = mapLayer === "heat" && !state.mapPlan;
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
  if (!state.map.hasLayer(heatLayer)) heatLayer.addTo(state.map);
}

export function setMapLayer(layer) {
  mapLayer = layer;
  $$("[data-layer]").forEach((button) => {
    const active = button.dataset.layer === layer;
    button.classList.toggle("selected", active);
    button.setAttribute("aria-pressed", String(active));
  });
  drawMap();
}

/** Open the city map centred on one defect, with its popup open and filters cleared. */
export function focusDefect(id) {
  const defect = state.defects.find((d) => d.id === id);
  if (!defect) return notice("Дефект не найден на карте. Обновите страницу.");
  state.mapKind = "";
  $$("[data-kind]").forEach((b) => b.classList.toggle("selected", b.dataset.kind === ""));
  $("#map-status").value = "";
  if ($("#map-plan-only")) $("#map-plan-only").checked = false;
  if (mapLayer === "heat") setMapLayer("points");
  else drawMap();
  showView("map");
  requestAnimationFrame(() => {
    $(".map-card").scrollIntoView({ block: "start", behavior: "instant" });
    state.map.invalidateSize();
    // Put the marker in the lower part of the map so the popup (with photo) fits above it.
    const size = state.map.getSize();
    const point = state.map.project([defect.lat, defect.lon], 17).subtract([0, size.y * 0.28]);
    state.map.setView(state.map.unproject(point, 17), 17, { animate: false });
    const marker = markersById.get(id);
    if (!marker) return;
    marker.openPopup();
    marker
      .getPopup()
      ?.getElement()
      ?.querySelector("img")
      ?.addEventListener("load", () => marker.getPopup().update(), { once: true });
  });
}

document.addEventListener("click", (event) => {
  const target = event.target.closest("[data-focus-defect]");
  if (target) focusDefect(Number(target.dataset.focusDefect));
});
