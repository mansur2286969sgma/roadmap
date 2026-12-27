/** Personal weight scenarios: sliders, presets, saving in the browser. */
import { $, $$, escapeHtml } from "../core/dom.js";
import { factorHints, factors } from "../core/format.js";
import { state } from "../core/state.js";
import { busy, notice } from "../core/ui.js";
import { invalidatePlan } from "./planner.js";

let weightsDirty = false;

export function drawWeights(weights) {
  state.currentWeights = { ...weights };
  const percentages = normalizePercentages(
    Object.fromEntries(Object.entries(weights).map(([key, v]) => [key, v * 100])),
  );
  $("#weight-sliders").innerHTML = Object.entries(percentages)
    .map(
      ([key, value]) =>
        `<div class="weight-control"><label for="weight-${key}">${factors[key]}<output id="output-${key}" for="weight-${key}">${value}%</output></label><input id="weight-${key}" type="range" min="0" max="100" step="1" value="${value}" data-weight="${key}"><small>${factorHints[key]}</small></div>`,
    )
    .join("");
  $$("[data-weight]").forEach((el) =>
    el.addEventListener("input", () => {
      weightsDirty = true;
      $("#weights-message").textContent = "Веса изменены. Примените их к своему сценарию.";
      $$("[data-scenario]").forEach((b) => b.classList.remove("selected"));
      updateWeightTotal();
      invalidatePlan();
    }),
  );
  updateWeightTotal();
}

export function readWeightPercentages() {
  return Object.fromEntries($$("[data-weight]").map((el) => [el.dataset.weight, Number(el.value)]));
}

export function updateWeightTotal() {
  const total = Object.values(readWeightPercentages()).reduce((a, b) => a + b, 0);
  $("#weights-total").textContent = `${total}%`;
  $("#weights-total").classList.toggle("invalid", total !== 100);
  $$("[data-weight]").forEach((el) => {
    $("#output-" + el.dataset.weight).textContent = el.value + "%";
  });
}

export function assertSavedWeights() {
  if (weightsDirty)
    throw new Error("Сначала примените веса к своему сценарию или выберите готовый вариант.");
}

$("#normalize-weights").addEventListener("click", () => {
  try {
    const percentages = normalizePercentages(readWeightPercentages());
    Object.entries(percentages).forEach(([key, v]) => {
      $("#weight-" + key).value = v;
    });
    weightsDirty = true;
    updateWeightTotal();
    invalidatePlan();
    $("#weights-message").textContent = "Веса нормализованы. Примените их к своему сценарию.";
  } catch (error) {
    notice(error.message);
  }
});

$("#weights-form").addEventListener("submit", (event) => {
  event.preventDefault();
  busy(event.target, async () => {
    const percentages = readWeightPercentages();
    if (Object.values(percentages).reduce((a, b) => a + b, 0) !== 100)
      throw new Error("Сумма весов должна быть 100%. Используйте нормализацию.");
    applyScenario(
      Object.fromEntries(Object.entries(percentages).map(([key, v]) => [key, v / 100])),
      "Мой сценарий",
    );
  });
});

export function normalizePercentages(values) {
  const total = Object.values(values).reduce((a, b) => a + b, 0);
  if (!Number.isFinite(total) || total <= 0)
    throw new Error("Хотя бы один вес должен быть больше нуля.");
  const parts = Object.entries(values).map(([key, v]) => ({
    key,
    value: Math.floor((v / total) * 100),
    fraction: ((v / total) * 100) % 1,
  }));
  let remaining = 100 - parts.reduce((sum, p) => sum + p.value, 0);
  [...parts]
    .sort((a, b) => b.fraction - a.fraction)
    .forEach((p) => {
      if (remaining > 0) {
        p.value++;
        remaining--;
      }
    });
  return Object.fromEntries(parts.map((p) => [p.key, p.value]));
}

export function validateScenario(weights) {
  if (
    !weights ||
    typeof weights !== "object" ||
    Object.keys(weights).length !== 4 ||
    !Object.keys(factors).every(
      (key) =>
        typeof weights[key] === "number" &&
        Number.isFinite(weights[key]) &&
        weights[key] >= 0 &&
        weights[key] <= 1,
    ) ||
    Math.abs(Object.values(weights).reduce((a, b) => a + b, 0) - 1) > 1e-6
  )
    throw new Error("Некорректные веса сценария.");
  return Object.fromEntries(Object.keys(factors).map((key) => [key, weights[key]]));
}

export function applyScenario(weights, name, presetKey = "") {
  drawWeights(validateScenario(weights));
  weightsDirty = false;
  state.scenarioName = name;
  $$("[data-scenario]").forEach((button) =>
    button.classList.toggle("selected", button.dataset.scenario === presetKey),
  );
  $("#scenario-caption").textContent = `Сценарий: ${name}. Польза = приоритет × серьёзность.`;
  $("#weights-message").textContent =
    "Применено только к вашим расчётам. Общие настройки не изменены.";
  invalidatePlan();
}

export function readSavedScenarios() {
  try {
    const stored = JSON.parse(localStorage.getItem("road-priority.scenarios.v1") || "[]");
    if (!Array.isArray(stored)) throw new Error("Invalid saved scenarios");
    return stored.slice(0, 8).flatMap((item) => {
      try {
        if (typeof item?.name !== "string" || !item.name.trim()) return [];
        return [{ name: item.name.trim().slice(0, 40), weights: validateScenario(item.weights) }];
      } catch {
        return [];
      }
    });
  } catch {
    $("#scenario-storage-message").textContent =
      "Сохранённые сценарии недоступны. Расчёты продолжат работать.";
    return [];
  }
}

export function renderSavedScenarios() {
  const saved = readSavedScenarios();
  $("#saved-scenarios").innerHTML = saved
    .map(
      (item, i) =>
        `<div class="saved-scenario"><button type="button" class="saved-scenario-load" data-load-scenario="${i}">${escapeHtml(item.name)} <span>↗</span></button><button type="button" class="saved-scenario-delete" data-delete-scenario="${i}" aria-label="Удалить сценарий ${escapeHtml(item.name)}">×</button></div>`,
    )
    .join("");
}

export function persistScenarios(items) {
  try {
    localStorage.setItem("road-priority.scenarios.v1", JSON.stringify(items));
  } catch {
    throw new Error(
      "Браузер не разрешил сохранение. Сценарий можно использовать до закрытия страницы.",
    );
  }
  renderSavedScenarios();
}

$("#save-personal-scenario").addEventListener("click", () => {
  try {
    assertSavedWeights();
    const name = $("#scenario-name").value.trim();
    if (!name) throw new Error("Введите название сценария перед сохранением.");
    const items = readSavedScenarios(),
      existing = items.findIndex((item) => item.name === name);
    const entry = { name: name.slice(0, 40), weights: validateScenario(state.currentWeights) };
    if (existing >= 0) items[existing] = entry;
    else {
      if (items.length >= 8)
        throw new Error(
          "Можно сохранить до 8 сценариев. Удалите ненужный или используйте существующее название.",
        );
      items.push(entry);
    }
    persistScenarios(items);
    $("#scenario-storage-message").textContent = "Сценарий сохранён в этом браузере.";
  } catch (error) {
    notice(error.message);
  }
});
