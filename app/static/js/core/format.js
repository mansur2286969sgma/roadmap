/** Russian labels and number/date formatting. */
import { locale } from "./i18n.js";
export const types = {
  pothole: "Яма",
  bump: "Кочка",
  manhole: "Просевший люк",
  marking: "Повреждённая разметка",
};

export const statuses = {
  new: "Новый",
  confirmed: "Подтверждён",
  in_progress: "В работе",
  fixed: "Устранён",
};

export const roads = {
  local: "Местная дорога",
  main: "Основная дорога",
  arterial: "Магистральная дорога",
};

export const factors = {
  severity: "Серьёзность",
  confirmations: "Подтверждения",
  road_class: "Класс дороги",
  age: "Давность",
};

export const factorHints = {
  severity: "Оценка повреждения от 1 до 5",
  confirmations: "Логарифм числа сообщений, до 100",
  road_class: "Значимость дороги для города",
  age: "Рост с насыщением, масштаб — 30 дней",
};

export const nextStatus = { new: "confirmed", confirmed: "in_progress", in_progress: "fixed" };

export const number = new Intl.NumberFormat(locale, { maximumFractionDigits: 0 });

export const decimal = new Intl.NumberFormat(locale, {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

export const money = (n) => `${number.format(n)} ₸`;

/** "от 45 000 до 165 000 ₸" */
export const moneyRange = (d) => `от ${number.format(d.cost_low)} до ${money(d.cost_high)}`;

export const areaText = (d) =>
  d.area_m2 == null
    ? "Площадь не указана, цена взята из таблицы"
    : `Площадь ${d.area_m2.toLocaleString(locale)} м² (${d.area_source === "photo" ? "оценка по фото" : "со слов автора"})`;

/** Road condition grades, best to worst. */
export const gradeColors = {
  A: "#3f8f63",
  B: "#8fae4d",
  C: "#d6a052",
  D: "#ca6651",
  E: "#9e3b2c",
};

export const score = (n) => decimal.format(n);

export const level = (n) => (n >= 0.65 ? "high" : n >= 0.4 ? "medium" : "low");

export const badge = (d) =>
  `<span class="score-badge ${level(d.priority)}">${score(d.priority)}</span>`;

export const locationText = (d) => `${d.lat.toFixed(5)}, ${d.lon.toFixed(5)}`;

const pluralRule = new Intl.PluralRules(locale);

/** plural(21, "день", "дня", "дней") → "21 день" */
export const plural = (n, one, few, many) =>
  `${number.format(n)} ${{ one, few, many }[pluralRule.select(n)] ?? few}`;

export const signedNumber = (n) => `${n > 0 ? "+" : ""}${number.format(n)}`;

export const signedScore = (n) => `${n > 0 ? "+" : ""}${score(Math.abs(n) < 1e-10 ? 0 : n)}`;

export const percent = (n) => `${Math.round(n * 100)}%`;

export const shortDate = (iso) =>
  new Date(iso + "T00:00:00").toLocaleDateString(locale, { day: "numeric", month: "short" });
