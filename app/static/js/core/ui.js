/** Notices, busy buttons and the chart tooltip. */
import { $ } from "./dom.js";

export function notice(message, success = false) {
  const el = $("#notice");
  el.textContent = message;
  el.hidden = false;
  el.classList.toggle("success", success);
  el.scrollIntoView({ block: "nearest", behavior: "instant" });
}

export async function busy(form, action) {
  const button = form.querySelector('[type="submit"]');
  if (button.disabled) return;
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
  try {
    await action();
  } catch (error) {
    notice(error.message);
  } finally {
    button.disabled = false;
    button.removeAttribute("aria-busy");
  }
}

export const tooltip = Object.assign(document.createElement("div"), {
  className: "chart-tooltip",
  role: "tooltip",
  hidden: true,
});

document.body.append(tooltip);

document.addEventListener("pointerover", (event) => {
  const target = event.target.closest("[data-tip]");
  if (!target) {
    tooltip.hidden = true;
    return;
  }
  tooltip.innerHTML = target.dataset.tip;
  tooltip.hidden = false;
  const box = target.getBoundingClientRect();
  const left = Math.min(
    window.innerWidth - tooltip.offsetWidth - 8,
    Math.max(8, box.left + box.width / 2 - tooltip.offsetWidth / 2),
  );
  tooltip.style.left = `${left + window.scrollX}px`;
  tooltip.style.top = `${box.top + window.scrollY - tooltip.offsetHeight - 8}px`;
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") tooltip.hidden = true;
});
