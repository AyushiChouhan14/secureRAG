import type { User } from "./types";

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

function csrfToken(): string {
  const row = document.cookie.split("; ").find((item) => item.startsWith("csrf_token="));
  if (!row) {
    return "";
  }
  return decodeURIComponent(row.slice("csrf_token=".length));
}

function errorMessage(body: unknown, fallback: string): string {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string") {
      return detail;
    }
    if (Array.isArray(detail)) {
      return detail
        .map((item) => (item && typeof item === "object" && "msg" in item ? String(item.msg) : ""))
        .filter(Boolean)
        .join(" ");
    }
  }
  return fallback;
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const method = (options.method ?? "GET").toUpperCase();
  const headers = new Headers(options.headers);
  if (method !== "GET" && method !== "HEAD") {
    headers.set("X-CSRF-Token", csrfToken());
    if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }
  }
  const response = await fetch(path, { ...options, headers, credentials: "include" });
  const text = await response.text();
  const payload: unknown = text ? JSON.parse(text) : null;
  if (!response.ok) {
    throw new ApiError(response.status, errorMessage(payload, response.statusText));
  }
  return payload as T;
}

export function login(email: string, password: string): Promise<{ user: User; csrf_token: string }> {
  return api("/api/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
}

export function logout(): Promise<{ ok: boolean }> {
  return api("/api/logout", { method: "POST" });
}

export async function downloadDocument(id: string, filename: string): Promise<void> {
  const response = await fetch(`/api/documents/${id}/download`, { credentials: "include" });
  if (!response.ok) {
    const text = await response.text();
    let payload: unknown = null;
    try {
      payload = text ? JSON.parse(text) : null;
    } catch {
      payload = null;
    }
    throw new ApiError(response.status, errorMessage(payload, "Download failed"));
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

export function formatRate(numerator: number | null, denominator: number | null, percent: number | null): string {
  if (numerator === null || denominator === null) {
    return "No stored result";
  }
  if (percent === null) {
    return `${numerator}/${denominator}, percentage not computed`;
  }
  return `${numerator}/${denominator} = ${percent.toFixed(2)}%`;
}
