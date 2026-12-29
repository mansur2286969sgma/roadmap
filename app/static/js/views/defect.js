/** Defect card dialog with factor breakdown and status changes. */
import { adminToken, api, askAdminToken } from "../core/api.js";
import { $, escapeHtml } from "../core/dom.js";
import {
  areaText,
  moneyRange,
  badge,
  factors,
  locationText,
  money,
  nextStatus,
  number,
  roads,
  score,
  statuses,
  types,
} from "../core/format.js";
import { planViews, state } from "../core/state.js";
import { busy, notice } from "../core/ui.js";
import { refresh } from "../main.js";
import {
  afterPhotoForm,
  galleryHtml,
  reportsHtml,
  setPhotoHidden,
  uploadAfterPhoto,
} from "./photos.js";
import { invalidatePlan } from "./planner.js";

export async function openDefect(id) {
  const dialog = $("#defect-dialog"),
    body = $("#defect-detail");
  if (!dialog.open) dialog.showModal();
  body.innerHTML = '<p class="loading-inline">Загружаем объяснение…</p>';
  try {
    const live = await api(`/defects/${id}`);
    const context =
      state.activeView === "planner"
        ? planViews.get("main")?.plan
        : state.activeView === "map"
          ? state.mapPlan
          : null;
    const snapshot = context
      ? [...context.selected, ...context.rejected.map((r) => r.defect)].find((d) => d.id === id)
      : null;
    const d = {
      ...live,
      ...snapshot,
      status: live.status,
      status_history: live.status_history,
      photos: live.photos,
      reports: live.reports,
    };
    if (!dialog.open) return;
    body.innerHTML = `<div class="detail-heading"><h2>${types[d.defect_type]} #${d.id}</h2>${badge(d)}</div><div class="detail-location">${locationText(d)} · ${roads[d.road_class]}</div><span class="status-badge ${d.status}">${statuses[d.status]}</span><div class="detail-info"><span>Серьёзность <strong>${d.max_severity}/5</strong></span><span>Сообщений <strong>${d.confirmations_count}</strong></span><span>Ремонт <strong>${money(d.estimated_cost)}</strong></span></div>${galleryHtml(d.photos)}${reportsHtml(d.reports)}<h3>Из чего складывается приоритет</h3><p class="detail-caption">Опасность типа «${types[d.defect_type]}»: ×${score(d.type_danger)}. Уже учтена в каждой строке.</p>${Object.entries(
      d.explanation,
    )
      .map(
        ([key, p]) =>
          `<div class="factor-row"><div class="factor-label"><span>${factors[key]} · вес ${number.format(p.weight * 100)}%</span><strong>+${score(p.contribution)}</strong></div><div class="factor-bar"><span style="width:${p.contribution * 100}%"></span></div></div>`,
      )
      .join(
        "",
      )}<p class="detail-caption">${snapshot ? `Сценарий: ${escapeHtml(state.scenarioName)}. ` : "Общие веса. "}Вклад = фактор × вес × опасность типа. Сумма вкладов: ${score(d.priority)} из 1.<br>Первое сообщение: ${new Date(d.first_reported_at).toLocaleDateString("ru-RU")}. ${areaText(d)}. Ремонт ${moneyRange(d)}: ориентир по условным расценкам, а не смета.</p>${nextStatus[d.status] && state.adminRequired && !adminToken() ? '<p class="detail-caption admin-note">🔒 Демо-версия: смена статуса доступна администратору.</p>' : ""}${nextStatus[d.status] ? `<form class="detail-status-form" id="status-form"><label>Следующий статус<select name="status"><option value="${nextStatus[d.status]}">${statuses[nextStatus[d.status]]}</option></select></label><button type="submit" class="button primary">Обновить</button></form>` : '<p class="detail-caption">Дефект устранён. Новое сообщение создаст новый дефект.</p>'}<ul class="history-list">${d.status_history.map((h) => `<li>${new Date(h.changed_at).toLocaleString("ru-RU")} · ${statuses[h.old_status]} → ${statuses[h.new_status]}</li>`).join("")}</ul>${afterPhotoForm(d)}`;
    body.querySelectorAll("[data-photo-toggle]").forEach((button) =>
      button.addEventListener("click", async () => {
        button.disabled = true;
        try {
          await setPhotoHidden(
            Number(button.dataset.photoToggle),
            button.dataset.hidden !== "true",
          );
          await refresh();
          await openDefect(id);
        } catch (error) {
          notice(error.message);
          button.disabled = false;
        }
      }),
    );
    const afterForm = $("#after-photo-form");
    if (afterForm)
      afterForm.addEventListener("submit", (event) => {
        event.preventDefault();
        busy(afterForm, async () => {
          await uploadAfterPhoto(id, afterForm);
          await refresh();
          await openDefect(id);
        });
      });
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
