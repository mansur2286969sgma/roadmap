/** Analytics dashboard: KPIs and charts. */
import { api } from "../core/api.js";
import { locale } from "../core/i18n.js";
import { $, escapeHtml } from "../core/dom.js";
import {
  level,
  money,
  moneyRange,
  number,
  percent,
  roads,
  score,
  shortDate,
  statuses,
  types,
} from "../core/format.js";
import { state } from "../core/state.js";

export async function loadAnalytics() {
  if (state.analyticsData) return renderAnalytics(state.analyticsData);
  try {
    state.analyticsData = await api("/analytics");
    renderAnalytics(state.analyticsData);
  } catch (error) {
    $("#analytics-kpis").innerHTML = `<p class="error-text">${escapeHtml(error.message)}</p>`;
  }
}

export function kpi(label, value, caption, tone = "") {
  return `<article class="stat-card"><span>${label}</span><strong class="${tone}">${value}</strong><small>${caption}</small></article>`;
}

export function columnChart(items, { label, value, tip, color = () => "", axis }) {
  const max = Math.max(1, ...items.map(value));
  const bars = items
    .map((item) => {
      const v = value(item);
      return `<div class="column" role="img" data-tip="${tip(item)}" aria-label="${label(item)}: ${v}"><span class="column-value">${v || ""}</span><span class="column-bar ${color(item)}" style="height:${(v / max) * 100}%"></span></div>`;
    })
    .join("");
  return `<div class="column-chart">${bars}</div><div class="column-axis">${axis}</div>`;
}

export function barList(rows) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return `<div class="bar-list">${rows
    .map(
      (r) =>
        `<div class="bar-row" data-tip="${r.tip}"><div class="bar-label"><span>${r.label}</span><strong>${r.valueText ?? number.format(r.value)}</strong></div><div class="bar-track"><span class="${r.tone || ""}" style="width:${(r.value / max) * 100}%"></span></div>${r.note ? `<small>${r.note}</small>` : ""}</div>`,
    )
    .join("")}</div>`;
}

function renderCondition() {
  const { zones, average_score: average, average_grade: grade } = state.condition ?? { zones: [] };
  $("#condition-average").textContent =
    average == null ? "" : `В среднем ${Math.round(average)} из 100 · ${grade}`;
  const worst = zones.filter((z) => z.open_count).slice(0, 5);
  $("#condition-list").innerHTML = worst.length
    ? `<div class="zone-list">${worst
        .map(
          (z) =>
            `<button type="button" class="zone-row" data-zone="${z.rank}"><span class="grade-badge grade-${z.grade}">${z.grade}</span><span><strong>Участок №${z.rank} · ${Math.round(z.score)} из 100</strong><small>Не устранено: ${z.open_count} · ремонт ${moneyRange(z)}</small></span><span class="zone-link">На карте →</span></button>`,
        )
        .join(
          "",
        )}</div><p class="zone-note">Участок — квадрат 500 × 500 м. Индекс падает с числом и серьёзностью неустранённых дефектов. Учтены только места, откуда есть сообщения.</p>`
    : '<p class="empty">Неустранённых дефектов нет.</p>';
}

export function renderAnalytics(a) {
  const empty = a.defects_count === 0;
  $("#analytics-empty").hidden = !empty;
  $(".analytics-grid").hidden = empty;
  $("#analytics-kpis").innerHTML = [
    kpi(
      "Открытых дефектов",
      number.format(a.open_count),
      `из ${number.format(a.defects_count)} в реестре`,
    ),
    kpi("Стоимость очереди", money(a.backlog_cost), "Оценка ремонта всех открытых", "orange-text"),
    kpi(
      "Средний приоритет",
      score(a.avg_open_priority),
      `Высокий у ${a.by_level.high} из ${a.open_count} открытых`,
    ),
    kpi("Устранено", percent(a.fixed_share), `${a.fixed_count} дефектов закрыто`, "green-text"),
  ].join("");

  renderCondition();

  const weeks = a.weekly_reports;
  const total = weeks.reduce((sum, w) => sum + w.reports, 0);
  $("#weekly-total").textContent = `${number.format(total)} за 12 недель`;
  $("#chart-weekly").innerHTML = columnChart(weeks, {
    label: (w) => `Неделя с ${shortDate(w.week_start)}`,
    value: (w) => w.reports,
    tip: (w) => `<strong>${w.reports}</strong> сообщ.<br>неделя с ${shortDate(w.week_start)}`,
    axis: `<span>${shortDate(weeks[0].week_start)}</span><span>${shortDate(weeks.at(-1).week_start)}</span>`,
  });

  $("#chart-histogram").innerHTML =
    columnChart(a.priority_histogram, {
      label: (b) => `Приоритет ${score(b.from)}–${score(b.to)}`,
      value: (b) => b.count,
      tip: (b) =>
        `<strong>${b.count}</strong> дефектов<br>приоритет ${score(b.from)}–${score(b.to)}`,
      color: (b) => level(b.from + 0.001),
      axis: `<span>0</span><span>${(0.5).toLocaleString(locale)}</span><span>1</span>`,
    }) +
    `<div class="chart-legend"><span><i class="dot low"></i>Низкий · ${a.by_level.low}</span><span><i class="dot medium"></i>Средний · ${a.by_level.medium}</span><span><i class="dot high"></i>Высокий · ${a.by_level.high}</span></div>`;

  $("#chart-types").innerHTML = barList(
    Object.entries(a.by_type)
      .sort((x, y) => y[1].open - x[1].open)
      .map(([key, t]) => ({
        label: types[key],
        value: t.open,
        note: `Открыто ${t.open} из ${t.total} · ремонт ${money(t.backlog_cost)}`,
        tip: `<strong>${types[key]}</strong><br>${t.open} открыто · ${money(t.backlog_cost)}`,
      })),
  );
  $("#chart-status").innerHTML = barList(
    Object.entries(a.by_status).map(([key, count]) => ({
      label: `<span class="status-badge ${key}">${statuses[key]}</span>`,
      value: count,
      tone: key === "fixed" ? "bar-muted" : "",
      tip: `<strong>${statuses[key]}</strong><br>${count} дефектов`,
    })),
  );
  $("#chart-roads").innerHTML = barList(
    Object.entries(a.by_road_class).map(([key, r]) => ({
      label: roads[key],
      value: r.open,
      note: r.open ? `Средний приоритет ${score(r.avg_priority)}` : "Открытых дефектов нет",
      tip: `<strong>${roads[key]}</strong><br>${r.open} открыто · средний балл ${score(r.avg_priority)}`,
    })),
  );
}
