/** Ready-made text of an appeal to the city administration, built from the defect card. */
import { $, escapeHtml } from "../core/dom.js";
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

export function appealHtml(d) {
  if (d.status === "fixed") return "";
  return `<details class="appeal"><summary>Обращение в акимат</summary><p class="detail-caption">Допишите адрес и контакты в скобках, скопируйте текст и отправьте его через <a href="${PORTAL}" target="_blank" rel="noopener">eOtinish ↗</a>. Сайт сам ничего не отправляет.</p><textarea id="appeal-text" rows="19" aria-label="Текст обращения">${escapeHtml(appealText(d))}</textarea><button type="button" class="button secondary compact-button" id="copy-appeal">Скопировать текст</button></details>`;
}

export function bindAppeal() {
  $("#copy-appeal")?.addEventListener("click", async () => {
    const field = $("#appeal-text");
    try {
      await navigator.clipboard.writeText(field.value);
      $("#copy-appeal").textContent = "Скопировано ✓";
    } catch {
      field.select();
      notice("Браузер не дал скопировать. Текст выделен — нажмите Ctrl+C.");
    }
  });
}
