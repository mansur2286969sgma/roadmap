/** "Before / after" card on the home page: the last confirmed repair, compared with a slider. */
import { $ } from "../core/dom.js";
import { types } from "../core/format.js";

const DAYS = { one: "день", few: "дня", many: "дней", other: "дня" };
const plural = new Intl.PluralRules("ru-RU");

/** Until there is a real repair to show, the budget card keeps its place. */
export function drawRepair(repair) {
  const card = $("#repair-card");
  card.hidden = !repair;
  $("#budget-teaser").hidden = Boolean(repair);
  if (!repair) {
    card.innerHTML = "";
    return;
  }
  const { defect_id: id, days } = repair;
  if (card.dataset.shown === repair.after_url && card.innerHTML) return; // keep the slider in place
  card.dataset.shown = repair.after_url;
  const name = `${types[repair.defect_type]} #${id}`;
  const when = days ? `за ${days} ${DAYS[plural.select(days)]}` : "в день сообщения";
  card.innerHTML = `<div class="repair-slider"><img src="${repair.before_url}" alt="До ремонта" /><img class="repair-after" src="${repair.after_url}" alt="После ремонта" /><span class="repair-tag">Было</span><span class="repair-tag after">Стало</span><span class="repair-handle" aria-hidden="true">↔</span><input type="range" min="0" max="100" value="50" aria-label="Сдвиньте, чтобы сравнить фото до и после ремонта" /></div><div class="repair-info"><h2>Последний ремонт</h2><strong>✓ ИИ: дефект устранён</strong><span>${name}: отремонтировано ${when}.</span><button type="button" class="text-link" data-defect="${id}">Открыть карточку →</button></div>`;
}

$("#repair-card").addEventListener("input", (event) =>
  event.target.parentElement.style.setProperty("--at", `${event.target.value}%`),
);
