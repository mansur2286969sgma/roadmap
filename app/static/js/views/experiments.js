/** Plan experiments: budget comparison and required repair. */
import { api } from "../core/api.js";
import { $ } from "../core/dom.js";
import { money, score, signedNumber, signedScore, types } from "../core/format.js";
import { planViews, state } from "../core/state.js";
import { busy } from "../core/ui.js";
import { planPayload, renderPlan } from "./planner.js";

let comparisonVersion = 0;

export function differenceButtons(ids, items, empty) {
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

export function renderExperiment(result, targetId, prefix, alternativeTitle, required = false) {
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

$("#comparison-form").addEventListener("submit", (event) => {
  event.preventDefault();
  busy(event.target, async () => {
    if (!$("#plan-form").reportValidity()) return;
    const version = state.dataVersion,
      revision = comparisonVersion;
    const result = await api("/plan/compare", {
      method: "POST",
      body: JSON.stringify(
        planPayload({ comparison_budget: Number($("#comparison-budget").value) }),
      ),
    });
    if (version !== state.dataVersion || revision !== comparisonVersion) return;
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
    const version = state.dataVersion,
      revision = state.requiredVersion;
    const result = await api("/plan/required", {
      method: "POST",
      body: JSON.stringify(
        planPayload({ required_defect_id: Number($("#required-defect").value) }),
      ),
    });
    if (version !== state.dataVersion || revision !== state.requiredVersion) return;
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
  state.requiredVersion++;
  $("#required-result").innerHTML = "";
});
