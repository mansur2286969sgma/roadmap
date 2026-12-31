/** Report form: optional photo with AI suggestion, GPS from the photo, map point, tracking link. */
import { api, apiForm } from "../core/api.js";
import { $, $$, escapeHtml } from "../core/dom.js";
import { level, money, moneyRange, statuses, types } from "../core/format.js";
import { lang, locale, tr } from "../core/i18n.js";
import { downscale, readGps } from "../core/image.js";
import { state } from "../core/state.js";
import { busy, notice } from "../core/ui.js";
import { refresh } from "../main.js";
import { addTiles } from "./map.js";
import { appealPanel } from "./appeal.js";
import { invalidatePlan } from "./planner.js";

const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;
const PHOTO_TYPES = ["image/jpeg", "image/png", "image/webp"];
const MY_REPORTS_KEY = "road-priority.my-reports";

let reportMap = undefined;
let reportMarker = undefined;
let lastPoint = "";
let photoBlob = null;
let previewUrl = null;
let photoVersion = 0;
let userTouched = { type: false, severity: false, area: false };
let quoteVersion = 0;
let quoteTimer = 0;

// --- Map point ---

export function initReportMap() {
  if (!window.L || !state.map) return;
  if (!reportMap) {
    reportMap = L.map("report-map").setView(state.map.getCenter(), 14);
    addTiles(reportMap);
    reportMap.on("click", (event) =>
      setPoint(event.latlng.lat, event.latlng.lng, "Точка выбрана на карте"),
    );
  }
  requestAnimationFrame(() => reportMap.invalidateSize());
  updateQuote();
  renderMyReports();
}

function setPoint(lat, lon, source, pan = false) {
  $("#report-lat").value = lat.toFixed(6);
  $("#report-lon").value = lon.toFixed(6);
  lastPoint = `${$("#report-lat").value},${$("#report-lon").value}`;
  $("#location-source").textContent = source;
  updateReportMarker();
  if (pan) panTo(lat, lon);
}

function panTo(lat, lon) {
  if (reportMap) reportMap.setView([lat, lon], Math.max(reportMap.getZoom(), 16));
}

/** Marker icon: the photo itself when one is attached, otherwise a plain pin. */
function markerIcon() {
  return previewUrl
    ? L.divIcon({
        className: "photo-pin",
        html: `<img src="${previewUrl}" alt="" />`,
        iconSize: [56, 64],
        iconAnchor: [28, 64],
      })
    : L.divIcon({ className: "report-pin", iconSize: [18, 18], iconAnchor: [9, 9] });
}

function refreshMarkerIcon() {
  if (reportMarker) reportMarker.setIcon(markerIcon());
}

export function updateReportMarker() {
  if (!reportMap) return;
  const lat = Number($("#report-lat").value),
    lon = Number($("#report-lon").value);
  if (!$("#report-lat").value || !$("#report-lon").value) return;
  if (Math.abs(lat) > 90 || Math.abs(lon) > 180) return;
  if (reportMarker) return reportMarker.setLatLng([lat, lon]);
  reportMarker = L.marker([lat, lon], {
    icon: markerIcon(),
    draggable: true,
    autoPan: true,
    title: "Перетащите, чтобы уточнить место",
  }).addTo(reportMap);
  reportMarker.on("dragend", () => {
    const { lat: newLat, lng } = reportMarker.getLatLng();
    setPoint(newLat, lng, "Маркер передвинут вручную");
  });
}

/** Parse "54.8733, 69.15", "54,8733; 69,15", "54.8733 69.15" or with N/E/S/W letters. */
export function parseCoordinates(text) {
  const source = String(text).trim().toUpperCase();
  const parts = source.includes(";")
    ? source.split(";")
    : (source.match(/-?\d+(?:[.,]\d+)?\s*°?\s*[NSEWСЮВЗ]?/g) ?? []);
  if (parts.length !== 2) return null;
  const values = parts.map((part) => {
    const number = Number(part.match(/-?\d+(?:[.,]\d+)?/)?.[0]?.replace(",", "."));
    return /[SWЮЗ]/.test(part) ? -Math.abs(number) : number;
  });
  let [lat, lon] = values;
  if (Math.abs(lat) > 90 && Math.abs(lon) <= 90) [lat, lon] = [lon, lat];
  if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null;
  if (Math.abs(lat) > 90 || Math.abs(lon) > 180) return null;
  return { lat, lon };
}

$("#coords-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const point = parseCoordinates($("#coords-input").value);
  if (!point)
    return notice("Не понял координаты. Пример: 54.8733, 69.1500 — сначала широта, потом долгота.");
  setPoint(point.lat, point.lon, "Координаты введены вручную", true);
});

$("#btn-geolocate").addEventListener("click", () => {
  if (!navigator.geolocation) return notice("Браузер не поддерживает геолокацию.");
  navigator.geolocation.getCurrentPosition(
    (position) =>
      setPoint(position.coords.latitude, position.coords.longitude, "Ваше местоположение", true),
    () => notice("Не удалось определить местоположение. Отметьте точку на карте."),
    { enableHighAccuracy: true, timeout: 10000 },
  );
});

[$("#report-lat"), $("#report-lon")].forEach((el) =>
  el.addEventListener("change", () => {
    const lat = Number($("#report-lat").value),
      lon = Number($("#report-lon").value);
    if (!$("#report-lat").value || !$("#report-lon").value) return;
    // A blur after the photo's GPS or a drag rewrote the field is not a manual edit.
    if (`${lat.toFixed(6)},${lon.toFixed(6)}` === lastPoint) return;
    if (Math.abs(lat) > 90 || Math.abs(lon) > 180)
      return notice("Координаты вне допустимого диапазона.");
    setPoint(lat, lon, "Координаты введены вручную", true);
  }),
);

// --- Photo, GPS and AI suggestion ---

async function handlePhoto(file) {
  if (!file || !PHOTO_TYPES.includes(file.type)) return notice("Выберите фото JPG, PNG или WebP.");
  if (file.size > MAX_UPLOAD_BYTES)
    return notice("Фото больше 10 МБ. Уменьшите размер и попробуйте снова.");
  const version = ++photoVersion;
  const gps = await readGps(file);
  let blob;
  try {
    blob = await downscale(file);
  } catch (error) {
    return notice(error.message);
  }
  if (version !== photoVersion) return;
  photoBlob = blob;
  clearPhotoArea();
  showPreview(blob, `${file.name} · подготовлено ${(blob.size / 1024).toFixed(0)} КБ`);
  if (gps) setPoint(gps.lat, gps.lon, "📍 Координаты взяты из GPS фото", true);
  else if (!$("#report-lat").value)
    $("#location-source").textContent = "В фото нет GPS — отметьте место на карте";
  analyze(blob, version);
}

function showPreview(blob, caption) {
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  previewUrl = URL.createObjectURL(blob);
  $("#photo-preview").src = previewUrl;
  $("#photo-boxes").innerHTML = "";
  $("#preview-caption").textContent = caption;
  $("#preview-box").hidden = false;
  $("#dropzone").hidden = true;
  refreshMarkerIcon();
}

function clearPhoto() {
  photoVersion++;
  photoBlob = null;
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  previewUrl = null;
  refreshMarkerIcon();
  $("#preview-box").hidden = true;
  $("#dropzone").hidden = false;
  $("#ai-panel").hidden = true;
  $("#photo-input").value = "";
  $("#ai-type-hint").hidden = $("#ai-severity-hint").hidden = true;
  clearPhotoArea();
}

async function analyze(blob, version) {
  const panel = $("#ai-panel"),
    status = $("#ai-status");
  panel.hidden = false;
  status.className = "loading-inline";
  status.textContent = "ИИ ищет дефекты и оценивает каждый, это до минуты…";
  $("#ai-detections").innerHTML = "";
  try {
    const form = new FormData();
    form.append("file", blob, "photo.jpg");
    form.append("language", lang);
    const result = await apiForm("/detect/preview", form);
    if (version !== photoVersion) return;
    const found = result.defects || [];
    await $("#photo-preview")
      .decode()
      .catch(() => {});
    if (version !== photoVersion) return;
    // Our own numbered boxes match the list; the detector's picture is only a fallback.
    if (!drawBoxes(found) && result.annotated_image)
      $("#photo-preview").src = "data:image/jpeg;base64," + result.annotated_image;
    renderDetections(found, result);
  } catch (error) {
    if (version !== photoVersion) return;
    status.className = "ai-note";
    status.textContent = `ИИ сейчас недоступен (${error.message}). Заполните тип и серьёзность сами — фото всё равно сохранится.`;
  }
}

$("#photo-preview").addEventListener("load", ({ target: img }) =>
  img.parentElement.style.setProperty("--ratio", img.naturalWidth / img.naturalHeight),
);

const BOX_COLORS = ["#ffb020", "#3ec1ff", "#ff6fae", "#8be04e", "#b79bff", "#ff7a4d"];
const boxColor = (i) => `--box-color: ${BOX_COLORS[i % BOX_COLORS.length]}`;

/** Outline every defect with the number and colour it has in the list. Returns how many. */
function drawBoxes(found) {
  const { naturalWidth: w, naturalHeight: h } = $("#photo-preview");
  const percent = (value, total) => (Math.min(Math.max(value / total, 0), 1) * 100).toFixed(2);
  const boxes = found.map((d, i) => {
    const b = d.bbox;
    if (!w || !h || !b || ![b.x, b.y, b.width, b.height].every(Number.isFinite)) return "";
    const left = percent(b.x - b.width / 2, w),
      top = percent(b.y - b.height / 2, h),
      right = percent(b.x + b.width / 2, w),
      bottom = percent(b.y + b.height / 2, h);
    // Big boxes go below small ones, so that a pit inside another box stays reachable.
    const order = 1000 - Math.round(((right - left) * (bottom - top)) / 10);
    return `<div class="photo-box" data-box="${i}" style="${boxColor(i)}; z-index: ${order}; left: ${left}%; top: ${top}%; width: ${right - left}%; height: ${bottom - top}%"><span class="box-number">${i + 1}</span></div>`;
  });
  $("#photo-boxes").innerHTML = boxes.join("");
  return boxes.filter(Boolean).length;
}

/** Highlight one defect both on the photo and in the list; null clears it. */
function highlightBox(index) {
  $("#photo-stage").classList.toggle("has-active", index != null);
  $$("#photo-boxes [data-box], #ai-detections [data-box]").forEach((el) =>
    el.classList.toggle("active", el.dataset.box === index),
  );
}

[$("#photo-boxes"), $("#ai-detections")].forEach((area) => {
  const point = (event) => highlightBox(event.target.closest("[data-box]")?.dataset.box ?? null);
  area.addEventListener("pointerover", point);
  area.addEventListener("click", point);
  area.addEventListener("pointerleave", (event) => {
    if (event.pointerType === "mouse") highlightBox(null);
  });
});

const isGraded = (d) => d.severity_source === "vision";

/** One recognised defect: type, how sure the detector is, grade and why it is so. */
function detectionItem(d, i) {
  const name = types[d.defect_type] || "Тип не распознан";
  const sure =
    d.confidence == null || d.confidence > 0.99 // the detector often says 100% about everything
      ? ""
      : `<small>Уверенность в находке ${Math.round(d.confidence * 100)}%</small><div class="confidence-bar"><span style="width:${Math.round(d.confidence * 100)}%"></span></div>`;
  const reason = d.reason || (d.doubted && "Второй ИИ не увидел здесь дефекта");
  const lone = d.unconfirmed ? "<small>Заметил только Gemini, проверьте на месте</small>" : "";
  const why = (reason ? `<p class="detected-reason">${escapeHtml(reason)}</p>` : "") + lone;
  // The box size alone says nothing about danger, so such a grade is not shown.
  const grade = isGraded(d)
    ? `<span class="score-badge ${level(d.severity / 5)}">${d.severity}/5</span>`
    : '<span class="score-badge">без оценки</span>';
  const several = detections.found.length > 1;
  const pick =
    i === detections.chosen
      ? '<span class="picked">в форме</span>'
      : `<button type="button" class="text-link" data-pick="${i}">Взять в форму</button>`;
  return `<div class="detected-item" data-box="${i}" style="${boxColor(i)}"><span class="box-number">${i + 1}</span><div><strong>${name}</strong>${why}${sure}${several ? pick : ""}</div>${grade}</div>`;
}

/** How the grade was made and what the person should double-check. */
function severityNote(best, { agreement, vision_error: problem }) {
  if (!types[best.defect_type]) return "Тип дефекта не распознан — выберите его сами.";
  if (agreement === false)
    return "Второй ИИ не увидел здесь дефекта. Проверьте фото и оценку внимательно.";
  if (!isGraded(best))
    return `Серьёзность ИИ не оценил${problem ? `: ${problem}` : ""}. Выберите её сами.`;
  return best.scale_reference
    ? `Размер оценён по масштабу: ${best.scale_reference}. Проверьте и поправьте, если не согласны.`
    : "На фото не с чем сравнить размер. Точнее будет, если в кадре есть колесо, бордюр или обувь.";
}

let detections = { found: [], result: {}, chosen: 0 };

function renderDetections(found, result) {
  detections = { found, result, chosen: 0 };
  drawDetections();
  if (found.length) fillForm(found[0]);
}

function drawDetections() {
  const { found, result, chosen } = detections;
  const status = $("#ai-status");
  status.className = "ai-note";
  if (!found.length) {
    status.textContent = "Нейросеть не нашла дефектов. Если он есть — укажите тип вручную.";
    return;
  }
  status.innerHTML = `<strong>ИИ нашёл: ${found.length}</strong> <span>· форма заполнена по №${chosen + 1}. ${escapeHtml(severityNote(found[chosen], result))}</span>${result.vision_error ? ' <button type="button" class="text-link" data-ai-retry>Повторить</button>' : ""}`;
  $("#ai-detections").innerHTML = found.map(detectionItem).join("");
}

/** Copy a recognised defect into the form. What the person has set by hand stays. */
function fillForm(defect) {
  if (!userTouched.type && types[defect.defect_type]) {
    $("#report-type").value = defect.defect_type;
    $("#ai-type-hint").hidden = false;
  }
  if (!userTouched.severity) {
    const severity = isGraded(defect) ? defect.severity : 3;
    $("#severity").value = severity;
    $("#severity-value").textContent = severity + " из 5";
    $("#ai-severity-hint").hidden = !isGraded(defect);
  }
  if (!userTouched.area) {
    const fits = defect.area_m2 && $("#report-type").value === defect.defect_type;
    $("#report-area").value = fits ? defect.area_m2 : "";
    $("#ai-area-hint").hidden = !fits;
  }
  updateQuote();
}

$("#ai-detections").addEventListener("click", (event) => {
  const button = event.target.closest("[data-pick]");
  if (!button) return;
  detections.chosen = Number(button.dataset.pick);
  // An explicit choice of another defect replaces the values of the previous one.
  userTouched = { type: false, severity: false, area: false };
  drawDetections();
  fillForm(detections.found[detections.chosen]);
});

$("#ai-status").addEventListener("click", (event) => {
  if (event.target.closest("[data-ai-retry]") && photoBlob) analyze(photoBlob, photoVersion);
});

/** Drop a size guessed from a photo; a size typed by the person stays. */
function clearPhotoArea() {
  if (!userTouched.area) $("#report-area").value = "";
  $("#ai-area-hint").hidden = true;
  updateQuote();
}

// --- Repair cost preview ---

const areaValue = () => {
  const area = $("#report-area");
  return $("#report-type").value !== "manhole" && area.value && area.validity.valid
    ? Number(area.value)
    : null;
};
const areaSource = () => (userTouched.area ? "manual" : "photo");

function updateQuote() {
  $("#area-field").hidden = $("#report-type").value === "manhole";
  const version = ++quoteVersion;
  clearTimeout(quoteTimer);
  quoteTimer = setTimeout(async () => {
    const box = $("#cost-preview");
    const query = new URLSearchParams({
      defect_type: $("#report-type").value,
      severity: $("#severity").value,
    });
    const area = areaValue();
    if (area) {
      query.set("area_m2", area);
      query.set("area_source", areaSource());
    }
    try {
      const quote = await api(`/estimate?${query}`);
      if (version !== quoteVersion) return;
      box.innerHTML = `<span>Примерный ремонт</span><strong>≈ ${money(quote.estimated_cost)}</strong><small>${moneyRange(quote)} · условные расценки, не смета</small>`;
      box.hidden = false;
    } catch {
      if (version === quoteVersion) box.hidden = true;
    }
  }, 250);
}

$("#report-area").addEventListener("input", () => {
  userTouched.area = $("#report-area").value !== "";
  $("#ai-area-hint").hidden = true;
  updateQuote();
});

async function loadSample() {
  try {
    const response = await fetch("/static/sample_pothole.jpg");
    const blob = await response.blob();
    await handlePhoto(new File([blob], "sample_pothole.jpg", { type: "image/jpeg" }));
  } catch {
    notice("Не удалось загрузить пример.");
  }
}

const dropzone = $("#dropzone");
$("#photo-pick").addEventListener("click", () => $("#photo-input").click());
dropzone.addEventListener("dragover", (event) => {
  event.preventDefault();
  dropzone.classList.add("dragover");
});
dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
dropzone.addEventListener("drop", (event) => {
  event.preventDefault();
  dropzone.classList.remove("dragover");
  if (event.dataTransfer.files.length) handlePhoto(event.dataTransfer.files[0]);
  else notice("Перетащите файл фото с компьютера или вставьте картинку через Ctrl+V.");
});
$("#photo-input").addEventListener("change", () => handlePhoto($("#photo-input").files[0]));
$("#btn-sample-img").addEventListener("click", loadSample);
$("#photo-remove").addEventListener("click", clearPhoto);
window.addEventListener("paste", (event) => {
  if (state.activeView !== "report") return;
  const item = [...(event.clipboardData?.items || [])].find(
    (i) => i.kind === "file" && i.type.startsWith("image/"),
  );
  if (item) handlePhoto(item.getAsFile());
});

$("#severity").addEventListener("input", (event) => {
  userTouched.severity = true;
  $("#ai-severity-hint").hidden = true;
  $("#severity-value").textContent = event.target.value + " из 5";
  updateQuote();
});
$("#report-type").addEventListener("change", () => {
  userTouched.type = true;
  $("#ai-type-hint").hidden = true;
  updateQuote();
});

// --- Submit and "my reports" ---

function readMyReports() {
  try {
    const items = JSON.parse(localStorage.getItem(MY_REPORTS_KEY) || "[]");
    return Array.isArray(items) ? items.filter((r) => typeof r.token === "string") : [];
  } catch {
    return [];
  }
}
function rememberReport(entry) {
  try {
    localStorage.setItem(MY_REPORTS_KEY, JSON.stringify([entry, ...readMyReports()].slice(0, 20)));
  } catch {
    // Without storage the tracking link is still shown once after sending.
  }
}
export const trackUrl = (token) => `${location.origin}${location.pathname}#track/${token}`;

async function renderMyReports() {
  const items = readMyReports();
  $("#my-reports-card").hidden = !items.length;
  if (!items.length) return;
  $("#my-reports").innerHTML = items
    .map(
      (r) =>
        `<li><a href="#track/${encodeURIComponent(r.token)}">${types[r.defect_type] || "Дефект"} · сообщение #${r.id}</a><span class="muted">${new Date(r.created_at).toLocaleDateString(locale)}</span><span class="status-badge" data-status-for="${escapeHtml(r.token)}">…</span></li>`,
    )
    .join("");
  await Promise.all(
    items.slice(0, 10).map(async (r) => {
      const badge = document.querySelector(`[data-status-for="${CSS.escape(r.token)}"]`);
      try {
        const track = await api(`/track/${encodeURIComponent(r.token)}`);
        badge.className = `status-badge ${track.defect.status}`;
        badge.textContent = statuses[track.defect.status];
      } catch {
        badge.textContent = "—";
      }
    }),
  );
}

$("#report-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const form = event.target;
  busy(form, async () => {
    const data = Object.fromEntries(new FormData(form));
    for (const key of ["lat", "lon", "severity"]) data[key] = Number(data[key]);
    data.area_m2 = areaValue();
    data.area_source = areaSource();
    data.description = data.description.trim() || null;
    const result = await api("/reports", { method: "POST", body: JSON.stringify(data) });
    let photoNote = "";
    if (photoBlob) {
      try {
        const upload = new FormData();
        upload.append("file", photoBlob, "photo.jpg");
        upload.append("token", result.tracking_token);
        await apiForm(`/reports/${result.id}/photo`, upload);
        photoNote = " Фото прикреплено.";
      } catch (error) {
        photoNote = ` Фото не сохранилось: ${error.message}`;
      }
    }
    rememberReport({
      token: result.tracking_token,
      id: result.id,
      defect_id: result.defect_id,
      defect_type: data.defect_type,
      created_at: new Date().toISOString(),
    });
    renderMyReports();
    const link = trackUrl(result.tracking_token);
    $("#report-result").className = "form-result success report-success";
    $("#report-result").innerHTML =
      `<strong>✓ Сообщение #${result.id} принято.${escapeHtml(photoNote)}</strong><div class="sent-links"><button type="button" class="text-link" data-focus-defect="${result.defect_id}">Показать на карте</button><a class="text-link" href="#track/${encodeURIComponent(result.tracking_token)}">Статус</a><button type="button" class="text-link" data-copy-link="${escapeHtml(link)}">Скопировать личную ссылку</button></div><div id="sent-appeal"></div>`;
    form.elements.description.value = "";
    userTouched = { type: false, severity: false, area: false };
    clearPhoto();
    invalidatePlan();
    await Promise.all([refresh(), showAppeal(result.defect_id)]);
  });
});

/** The next step after sending. The report is already saved, so a failure here is not shown. */
async function showAppeal(defectId) {
  try {
    const defect = await api(`/defects/${defectId}`);
    if (defect.status !== "fixed") $("#sent-appeal").innerHTML = appealPanel(defect);
  } catch {
    $("#sent-appeal").innerHTML = "";
  }
}

document.addEventListener("click", async (event) => {
  const copy = event.target.closest("[data-copy-link]");
  if (!copy) return;
  try {
    await navigator.clipboard.writeText(copy.dataset.copyLink);
    copy.textContent = "Ссылка скопирована ✓";
  } catch {
    prompt(tr("Скопируйте личную ссылку:"), copy.dataset.copyLink);
  }
});
