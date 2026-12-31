/**
 * English version of the interface.
 *
 * The views are written in Russian and know nothing about languages. In the English version this
 * module replaces Russian text with its translation from en.js: once in the page itself, and then in
 * everything the views add. The observer runs before the browser paints, so nothing flickers.
 * Text without a translation (what residents write) stays as it is.
 */
import { exact, patterns } from "./en.js";

const CYRILLIC = /[а-яё]/i;
const ATTRIBUTES = ["placeholder", "aria-label", "title", "alt", "data-label"];
// The appeal goes to the city administration, so its text stays Russian.
const KEEP = "textarea, [data-original]";

export const lang = document.documentElement.lang === "en" ? "en" : "ru";
export const locale = lang === "en" ? "en-US" : "ru-RU";

/** `$1` in a template inserts the matched group as is, `{1}` inserts its translation. */
function fill(template, match) {
  return template.replace(/\$(\d)|\{(\d)\}/g, (_, plain, translated) =>
    plain ? (match[plain] ?? "") : tr(match[translated] ?? ""),
  );
}

export function tr(text) {
  if (lang !== "en" || !CYRILLIC.test(text)) return text;
  const source = text.trim();
  const key = source.replace(/\s+/g, " ");
  let result = exact[key];
  for (let i = 0; result === undefined && i < patterns.length; i++) {
    const match = key.match(patterns[i][0]);
    if (match) result = fill(patterns[i][1], match);
  }
  return result === undefined ? text : text.replace(source, () => result);
}

function translateText(node) {
  if (!CYRILLIC.test(node.data) || node.parentElement?.closest(KEEP)) return;
  const result = tr(node.data);
  if (result !== node.data) node.data = result;
}

function translateAttributes(element) {
  if (element.closest("[data-original]")) return;
  for (const name of ATTRIBUTES) {
    const value = element.getAttribute(name);
    if (value && CYRILLIC.test(value)) {
      const result = tr(value);
      if (result !== value) element.setAttribute(name, result);
    }
  }
}

function translateTree(root) {
  if (root.nodeType === Node.TEXT_NODE) return translateText(root);
  if (root.nodeType !== Node.ELEMENT_NODE) return;
  translateAttributes(root);
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const node = walker.currentNode;
    if (node.nodeType === Node.TEXT_NODE) translateText(node);
    else translateAttributes(node);
  }
}

if (lang === "en") {
  translateTree(document.body);
  new MutationObserver((changes) => {
    for (const { type, target, addedNodes } of changes) {
      if (type === "childList") addedNodes.forEach(translateTree);
      else if (type === "characterData") translateText(target);
      else translateAttributes(target);
    }
  }).observe(document.body, {
    subtree: true,
    childList: true,
    characterData: true,
    attributes: true,
    attributeFilter: ATTRIBUTES,
  });
}
document.documentElement.classList.remove("translating");

const toggle = document.querySelector("#lang-toggle");
toggle.textContent = lang === "en" ? "RU" : "EN";
toggle.lang = lang === "en" ? "ru" : "en";
toggle.setAttribute("aria-label", lang === "en" ? "Русская версия" : "English version");
toggle.addEventListener("click", () => {
  try {
    localStorage.setItem("road-priority.lang", lang === "en" ? "ru" : "en");
  } catch {
    // Without storage the language follows the browser.
  }
  location.reload();
});
