/** "About" page: the text is in index.html, the score is explained with a real defect. */
import { $, $$ } from "../core/dom.js";
import { badge, factors, money, number, score, types } from "../core/format.js";
import { state } from "../core/state.js";

/** The most urgent open defect; before the first report the formula is shown without numbers. */
export function drawAbout() {
  const top = state.defects
    .filter((d) => d.status !== "fixed")
    .sort((a, b) => b.priority - a.priority)[0];
  const rows = Object.entries(top?.explanation || {}).map(
    ([key, part]) =>
      `<div class="factor-row"><div class="factor-label"><span>${factors[key]} · вес ${number.format(part.weight * 100)}%</span><strong>+${score(part.contribution)}</strong></div><div class="factor-bar"><span style="width:${part.contribution * 100}%"></span></div></div>`,
  );
  const example = top
    ? `<p>Самый срочный дефект на сайте прямо сейчас:</p><div class="about-top"><strong>${types[top.defect_type]} #${top.id}</strong>${badge(top)}</div>${rows.join("")}<button type="button" class="text-link" data-defect="${top.id}">Открыть карточку →</button>`
    : "<p>Когда появится первое сообщение, здесь будет разбор настоящего дефекта.</p>";
  $("#about-example").innerHTML =
    `<h2>Из чего складывается балл</h2><p>У каждого фактора свой вес. Сумма умножается на опасность типа: яма важнее стёртой разметки.</p>${example}`;
}

$$("#view-about [data-num]").forEach((cell) => {
  cell.textContent = score(Number(cell.dataset.num));
});
$$("#view-about [data-money]").forEach((cell) => {
  cell.textContent = money(Number(cell.dataset.money));
});
