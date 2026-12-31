/** Photo gallery used by the defect card and the tracking page, with admin actions. */
import { locale } from "../core/i18n.js";
import { adminToken, api, apiForm, askAdminToken } from "../core/api.js";
import { escapeHtml } from "../core/dom.js";
import { downscale } from "../core/image.js";
import { state } from "../core/state.js";

export const canModerate = () => !state.adminRequired || Boolean(adminToken());

const date = (iso) => new Date(iso).toLocaleDateString(locale);

function tile(photo, admin) {
  const image = photo.hidden
    ? '<div class="photo-hidden">Скрыто модератором</div>'
    : `<a href="${photo.url}" target="_blank" rel="noopener"><img src="${photo.thumb_url}" loading="lazy" alt="${photo.kind === "after" ? "Фото после ремонта" : "Фото дефекта"} от ${date(photo.created_at)}" /></a>`;
  const action = admin
    ? `<button type="button" class="text-link photo-action" data-photo-toggle="${photo.id}" data-hidden="${photo.hidden}">${photo.hidden ? "Показать" : "Скрыть"}</button>`
    : "";
  return `<figure class="photo-tile${photo.hidden ? " is-hidden" : ""}">${image}<figcaption>${date(photo.created_at)}${photo.caption ? ` · ${escapeHtml(photo.caption)}` : ""}${action}</figcaption></figure>`;
}

const VERDICTS = {
  fixed: ["Дефект устранён", "good"],
  partial: ["Устранён не полностью", "warn"],
  not_fixed: ["Дефект остался", "bad"],
  different_place: ["Похоже, это другое место", "bad"],
  unclear: ["ИИ не уверен", "warn"],
};

/** What the vision model says about the repair; an administrator can ask it (again). */
function repairCheck(photo, admin) {
  const [title, tone] = VERDICTS[photo.verdict] || [];
  if (!title && !admin) return "";
  const button = admin
    ? `<button type="button" class="text-link" data-check-repair="${photo.id}">${title ? "Проверить ещё раз" : "Сравнить с помощью ИИ"}</button>`
    : "";
  const result = title
    ? `<strong>Проверка ИИ: ${title}</strong>${photo.verdict_note ? `<p>${escapeHtml(photo.verdict_note)}</p>` : ""}<small>Подсказка по двум фото. Решение принимает человек.</small>`
    : "";
  return `<div class="repair-check ${tone || ""}">${result}${button}</div>`;
}

/** HTML for "before / after" comparison plus both photo grids. */
export function galleryHtml(photos, { admin = canModerate() } = {}) {
  const before = photos.filter((p) => p.kind === "report"),
    after = photos.filter((p) => p.kind === "after");
  const lastVisible = (list) => [...list].reverse().find((p) => !p.hidden);
  const pair = lastVisible(before) && lastVisible(after);
  const compare = pair
    ? `<div class="before-after"><figure><img src="${lastVisible(before).url}" alt="До ремонта" /><figcaption>До</figcaption></figure><figure><img src="${lastVisible(after).url}" alt="После ремонта" /><figcaption>После</figcaption></figure></div>${repairCheck(lastVisible(after), admin)}`
    : "";
  const section = (title, list) =>
    list.length
      ? `<div class="gallery-section"><h3>${title} <span class="muted">${list.length}</span></h3><div class="photo-grid">${list.map((p) => tile(p, admin)).join("")}</div></div>`
      : "";
  if (!photos.length) return '<p class="detail-caption no-photos">Фото пока нет.</p>';
  return compare + section("Фото жителей", before) + section("После ремонта", after);
}

export function reportsHtml(reports) {
  const notes = reports.filter((r) => r.description);
  if (!notes.length) return "";
  return `<div class="gallery-section"><h3>Что пишут жители</h3><ul class="report-notes">${notes
    .map(
      (r) =>
        `<li><span class="muted">${date(r.created_at)} · серьёзность ${r.severity}/5</span>${escapeHtml(r.description)}</li>`,
    )
    .join("")}</ul></div>`;
}

export function afterPhotoForm(defect) {
  if (!canModerate() || !["in_progress", "fixed"].includes(defect.status)) return "";
  return `<form class="after-photo-form" id="after-photo-form"><h3>Фото после ремонта</h3><input type="file" name="file" accept="image/jpeg,image/png,image/webp" required aria-label="Фото после ремонта" /><input type="text" name="caption" maxlength="500" placeholder="Подпись, например: залатано 12 мая" aria-label="Подпись" /><button type="submit" class="button secondary compact-button">Загрузить</button></form>`;
}

async function withAdmin(request) {
  try {
    return await request();
  } catch (error) {
    if (error.status !== 401 || !askAdminToken()) throw error;
    return request();
  }
}

export function setPhotoHidden(id, hidden) {
  return withAdmin(() =>
    api(`/photos/${id}`, { method: "PATCH", body: JSON.stringify({ hidden }) }),
  );
}

export function checkRepair(photoId) {
  return withAdmin(() => api(`/photos/${photoId}/check`, { method: "POST" }));
}

export async function uploadAfterPhoto(defectId, form) {
  const file = form.elements.file.files[0];
  if (!file) throw new Error("Выберите фото.");
  const blob = await downscale(file);
  return withAdmin(() => {
    const data = new FormData();
    data.append("file", blob, "after.jpg");
    if (form.elements.caption.value.trim())
      data.append("caption", form.elements.caption.value.trim());
    return apiForm(`/defects/${defectId}/photos`, data);
  });
}
