/** AI road scanner: upload, Roboflow detection, saving to the registry. */
import { api, apiForm } from "../core/api.js";
import { $, escapeHtml } from "../core/dom.js";
import { level, types } from "../core/format.js";
import { state } from "../core/state.js";
import { notice } from "../core/ui.js";
import { refresh } from "../main.js";
import { addTiles } from "./map.js";
import { invalidatePlan } from "./planner.js";

let selectedScanFile = null;

let scanDefects = [];

let scanMap = null;

let scanMarker = null;

let previewUrl = null;

export const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;

export const SCAN_TYPES = ["image/jpeg", "image/png", "image/webp"];

export const dropzone = $("#dropzone");

export const scannerFile = $("#scanner-file");

export function setDragState(active) {
  dropzone.classList.toggle("dragover", active);
}

export function handleFileSelect(file) {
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

export async function loadFromUrl(url) {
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
  if (state.activeView !== "scanner") return;
  const item = [...(event.clipboardData?.items || [])].find(
    (i) => i.kind === "file" && i.type.startsWith("image/"),
  );
  if (item) {
    handleFileSelect(item.getAsFile());
    notice("Картинка вставлена из буфера обмена.", true);
  }
});

export function renderDetections() {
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

export function initScanMap() {
  if (!window.L || !state.map || $("#scanner-save-section").hidden) return;
  if (!scanMap) {
    scanMap = L.map("scan-map").setView(state.map.getCenter(), 13);
    addTiles(scanMap);
    scanMap.on("click", (event) => setScanPoint(event.latlng.lat, event.latlng.lng));
    const center = state.map.getCenter();
    setScanPoint(center.lat, center.lng);
  }
  requestAnimationFrame(() => scanMap.invalidateSize());
}

export function setScanPoint(lat, lon, pan = false) {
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
