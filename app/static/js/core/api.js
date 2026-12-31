/** HTTP client for the FastAPI backend, including the admin token. */
import { tr } from "./i18n.js";
import { notice } from "./ui.js";

export const ADMIN_TOKEN_KEY = "road-priority.admin-token";

export function adminToken() {
  try {
    return localStorage.getItem(ADMIN_TOKEN_KEY) || "";
  } catch {
    return "";
  }
}

export async function api(path, options = {}) {
  let response;
  try {
    response = await fetch(path, {
      ...options,
      headers: {
        "Content-Type": "application/json",
        ...(adminToken() ? { "X-Admin-Token": adminToken() } : {}),
        ...options.headers,
      },
    });
  } catch {
    throw new Error("Нет связи с сервером. Проверьте интернет и обновите страницу.");
  }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = body.detail;
    const error = new Error(
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? "Проверьте введённые значения. Координаты, серьёзность и бюджет должны быть в допустимых пределах."
          : "Не удалось выполнить запрос. Попробуйте ещё раз.",
    );
    error.status = response.status;
    throw error;
  }
  return body;
}

export function askAdminToken() {
  const token = prompt(tr("Статусы в демо-версии меняет администратор. Введите токен:"));
  if (!token) return false;
  try {
    localStorage.setItem(ADMIN_TOKEN_KEY, token.trim());
  } catch {
    notice("Браузер не разрешил сохранить токен.");
    return false;
  }
  return true;
}

/** POST multipart form data (photos). Sends the admin token when one is saved. */
export async function apiForm(path, formData) {
  let response;
  try {
    response = await fetch(path, {
      method: "POST",
      body: formData,
      headers: adminToken() ? { "X-Admin-Token": adminToken() } : {},
    });
  } catch {
    throw new Error("Нет связи с сервером. Проверьте интернет и обновите страницу.");
  }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(
      typeof body.detail === "string"
        ? body.detail
        : "Не удалось загрузить фото. Попробуйте ещё раз.",
    );
    error.status = response.status;
    throw error;
  }
  return body;
}
