/** Private tracking page (#track/<token>) for the author of a report. */
import { locale } from "../core/i18n.js";
import { api } from "../core/api.js";
import { $, escapeHtml } from "../core/dom.js";
import { badge, money, roads, statuses, types } from "../core/format.js";
import { galleryHtml, reportsHtml } from "./photos.js";

const STEPS = ["new", "confirmed", "in_progress", "fixed"];

export async function loadTrack(token) {
  const body = $("#track-body");
  body.innerHTML = '<p class="loading-inline">Загружаем статус…</p>';
  try {
    const { report, defect: d } = await api(`/track/${encodeURIComponent(token)}`);
    const reached = new Map([["new", d.first_reported_at]]);
    d.status_history.forEach((h) => reached.set(h.new_status, h.changed_at));
    const current = STEPS.indexOf(d.status);
    body.innerHTML = `<article class="card track-card"><div class="detail-heading"><h2>${types[d.defect_type]} #${d.id}</h2>${badge(d)}</div><p class="detail-location">${roads[d.road_class]} · сообщений о дефекте: ${d.confirmations_count} · оценка ремонта ${money(d.estimated_cost)}</p><ol class="status-steps">${STEPS.map(
      (step, i) =>
        `<li class="${i < current ? "done" : i === current ? "current" : ""}"><span class="step-dot">${i < current ? "✓" : i + 1}</span><strong>${statuses[step]}</strong><small>${reached.has(step) ? new Date(reached.get(step)).toLocaleDateString(locale) : "—"}</small></li>`,
    ).join(
      "",
    )}</ol><div class="track-report"><h3>Ваше сообщение #${report.id}</h3><p>${new Date(report.created_at).toLocaleString(locale)} · серьёзность ${report.severity}/5</p>${report.description ? `<blockquote>${escapeHtml(report.description)}</blockquote>` : ""}</div>${galleryHtml(d.photos, { admin: false })}${reportsHtml(d.reports)}<div class="plan-actions"><button type="button" class="button primary" data-focus-defect="${d.id}">Показать на карте ↗</button><button type="button" class="button secondary" data-defect="${d.id}">Карточка дефекта</button></div></article>`;
  } catch (error) {
    body.innerHTML = `<article class="card track-card"><p class="error-text">${escapeHtml(error.message)}</p><a href="#report">Сообщить о дефекте →</a></article>`;
  }
}
