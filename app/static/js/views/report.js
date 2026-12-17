/** Report form with a point picker map. */
import { api } from "../core/api.js";
import { $ } from "../core/dom.js";
import { state } from "../core/state.js";
import { busy } from "../core/ui.js";
import { refresh } from "../main.js";
import { addTiles } from "./map.js";
import { invalidatePlan } from "./planner.js";

let reportMap = undefined;

let reportMarker = undefined;

export function initReportMap() {
  if (!window.L || !state.map) return;
  if (!reportMap) {
    reportMap = L.map("report-map").setView(state.map.getCenter(), 14);
    addTiles(reportMap);
    reportMap.on("click", (event) => {
      $("#report-lat").value = event.latlng.lat.toFixed(6);
      $("#report-lon").value = event.latlng.lng.toFixed(6);
      updateReportMarker();
    });
  }
  requestAnimationFrame(() => reportMap.invalidateSize());
}

export function updateReportMarker() {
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

$("#severity").addEventListener("input", (event) => {
  $("#severity-value").textContent = event.target.value + " из 5";
});

[$("#report-lat"), $("#report-lon")].forEach((el) =>
  el.addEventListener("change", updateReportMarker),
);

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
