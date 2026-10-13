// Thin API client. All requests are same-origin (/api is proxied to FastAPI by Next.js),
// so the httpOnly session cookie is sent automatically and never touched by JS.

export type ApiErrorDetail = { field?: string; message?: string; type?: string };

export class ApiError extends Error {
  status: number;
  code: string;
  details: ApiErrorDetail[] | unknown;
  constructor(status: number, code: string, message: string, details?: unknown) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
  fieldErrors(): Record<string, string> {
    const out: Record<string, string> = {};
    if (Array.isArray(this.details)) {
      for (const d of this.details as ApiErrorDetail[]) if (d.field) out[d.field] = d.message ?? "Invalid";
    }
    return out;
  }
}

type Query = Record<string, string | number | boolean | string[] | undefined | null>;

export function qs(params?: Query): string {
  if (!params) return "";
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "") continue;
    if (Array.isArray(v)) v.forEach((x) => sp.append(k, x));
    else sp.append(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

async function request<T>(method: string, path: string, body?: unknown, query?: Query): Promise<T> {
  const init: RequestInit = { method, credentials: "same-origin", headers: {} };
  if (body instanceof FormData) {
    init.body = body;
  } else if (body !== undefined) {
    init.body = JSON.stringify(body);
    (init.headers as Record<string, string>)["Content-Type"] = "application/json";
  }
  let res: Response;
  try {
    res = await fetch(`/api${path}${qs(query)}`, init);
  } catch {
    throw new ApiError(0, "network_error", "Cannot reach the server. Check that the API is running.");
  }
  const text = await res.text();
  const data = text ? safeJson(text) : null;
  if (!res.ok) {
    const err = (data as { error?: { code?: string; message?: string; details?: unknown } })?.error;
    throw new ApiError(res.status, err?.code ?? "http_error", err?.message ?? `Request failed (${res.status})`, err?.details);
  }
  return data as T;
}

function safeJson(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

export const api = {
  get: <T>(path: string, query?: Query) => request<T>("GET", path, undefined, query),
  post: <T>(path: string, body?: unknown, query?: Query) => request<T>("POST", path, body ?? {}, query),
  put: <T>(path: string, body?: unknown) => request<T>("PUT", path, body ?? {}),
  patch: <T>(path: string, body?: unknown) => request<T>("PATCH", path, body ?? {}),
  upload: <T>(path: string, form: FormData) => request<T>("POST", path, form),
  url: (path: string, query?: Query) => `/api${path}${qs(query)}`,
};

export function errorMessage(e: unknown): string {
  if (e instanceof ApiError) {
    const fields = e.fieldErrors();
    const extra = Object.entries(fields)
      .slice(0, 3)
      .map(([f, m]) => `${f}: ${m}`)
      .join("; ");
    return extra ? `${e.message} — ${extra}` : e.message;
  }
  return e instanceof Error ? e.message : "Something went wrong";
}
