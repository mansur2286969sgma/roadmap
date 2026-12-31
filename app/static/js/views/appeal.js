/** Ready-made text of an appeal to the city administration, built from the defect card. */
import { escapeHtml } from "../core/dom.js";
import { locationText } from "../core/format.js";
import { notice } from "../core/ui.js";

const PORTAL = "https://eotinish.kz";
const NAMES = {
  pothole: "яма на проезжей части",
  bump: "неровность дорожного покрытия (бугор или колея)",
  manhole: "просевший или выступающий люк",
  marking: "стёртая дорожная разметка",
};
const isLocal = () => ["localhost", "127.0.0.1"].includes(location.hostname);
const day = (iso) => new Date(iso).toLocaleDateString("ru-RU");

/** Only facts from the card. What the site does not know is left in brackets for the author. */
export function appealText(d) {
  const photo = [...d.photos].reverse().find((p) => p.kind === "report" && !p.hidden);
  const [lat, lon] = [d.lat, d.lon].map((value) => value.toFixed(5));
  const links = isLocal()
    ? []
    : [
        photo && `Фото: ${location.origin}${photo.url}`,
        `Карточка дефекта: ${location.origin}/#defect/${d.id}`,
      ];
  return [
    "В акимат города Петропавловска",
    "",
    "Прошу провести осмотр и устранить дефект дороги.",
    "",
    `Что: ${NAMES[d.defect_type]}`,
    "Адрес: [улица, дом или ориентир]",
    `Координаты: ${locationText(d)}`,
    `На карте: https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=18/${lat}/${lon}`,
    `Предварительная серьёзность: ${d.max_severity} из 5`,
    d.area_m2 && `Примерная площадь: ${d.area_m2.toLocaleString("ru-RU")} м²`,
    `Первое сообщение: ${day(d.first_reported_at)}, всего сообщений: ${d.confirmations_count}`,
    ...links,
    "",
    "Прошу сообщить о принятом решении и сроках ремонта.",
    "",
    "[ФИО, телефон]",
  ]
    .filter((line) => line || line === "")
    .join("\n");
}

const ADDRESS = /^Адрес: .*$/m;

/** Address field and editable text. Works both in the defect card and right after sending. */
function appealBody(d) {
  return `<label class="appeal-address">Адрес или ориентир<input type="text" data-appeal-address maxlength="200" placeholder="Например: ул. Абая, 12, напротив магазина" /></label><textarea data-appeal-text rows="22" aria-label="Текст обращения">${escapeHtml(appealText(d))}</textarea><div class="appeal-actions"><button type="button" class="button primary" data-copy-appeal>Скопировать текст</button><a class="button secondary" href="${PORTAL}" target="_blank" rel="noopener">Открыть eOtinish ↗</a></div><p class="detail-caption">Впишите в конце ФИО и телефон. Сайт сам ничего не отправляет: обращение подаёте вы.</p>`;
}

export function appealHtml(d) {
  if (d.status === "fixed") return "";
  return `<details class="appeal"><summary>Обращение в акимат</summary><div data-appeal>${appealBody(d)}</div></details>`;
}

export function appealPanel(d) {
  return `<section class="appeal-panel" data-appeal><h3>Отправьте обращение в акимат</h3><p>Текст уже готов. Осталось дописать адрес.</p>${appealBody(d)}</section>`;
}

const textOf = (element) => element.closest("[data-appeal]").querySelector("[data-appeal-text]");

document.addEventListener("input", (event) => {
  if (!event.target.matches("[data-appeal-address]")) return;
  const field = textOf(event.target);
  const address = event.target.value.trim() || "[улица, дом или ориентир]";
  // Only this line changes: whatever the person has typed elsewhere stays.
  field.value = field.value.replace(ADDRESS, () => `Адрес: ${address}`);
});

document.addEventListener("keydown", (event) => {
  // The panel sits inside the report form, where Enter would send the report again.
  if (event.key === "Enter" && event.target.matches?.("[data-appeal-address]"))
    event.preventDefault();
});

document.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-copy-appeal]");
  if (!button) return;
  const field = textOf(button);
  try {
    await navigator.clipboard.writeText(field.value);
    button.textContent = "Скопировано ✓";
    setTimeout(() => (button.textContent = "Скопировать текст"), 2500);
  } catch {
    field.select();
    notice("Браузер не дал скопировать. Текст выделен — нажмите Ctrl+C.");
  }
});
