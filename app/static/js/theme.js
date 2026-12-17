/** Light/dark theme toggle. */
import { $ } from "./core/dom.js";

export function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  $("#theme-toggle").setAttribute("aria-pressed", String(theme === "dark"));
  $('meta[name="theme-color"]').content = theme === "dark" ? "#0d1714" : "#12251f";
}

$("#theme-toggle").addEventListener("click", () => {
  const theme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  applyTheme(theme);
  try {
    localStorage.setItem("road-priority.theme", theme);
  } catch {
    // Тема будет действовать до перезагрузки страницы.
  }
});

applyTheme(document.documentElement.dataset.theme === "dark" ? "dark" : "light");
