// Small client for the Plealine API. The token is kept in this browser only.
export const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
const TOKEN_KEY = "fm_token";

export type Role = "admin" | "partner" | "associate" | "clerk" | "hr";

export interface Me {
  id: string;
  email: string;
  name: string;
  role: Role;
  matter_ids: string[];
  capabilities: Record<string, boolean>;
}

export interface Citation {
  n: number;
  document_id: string;
  chunk_id: number;
  title: string;
  kind: "document" | "meeting" | "voice_note";
  matter: string | null;
  client: string | null;
  page: number | null;
  start_sec: number | null;
  end_sec: number | null;
  speaker: string | null;
  quote: string;
  label: string;
}

export interface AskResult {
  question?: string;
  answer: string;
  runtime_ms: number;
  e2e_ms?: number;
  refused: boolean;
  reason: string | null;
  citations: Citation[];
}

export interface Matter {
  id: string;
  name: string;
  code: string;
  client_id: string;
  client_name: string;
  member_ids: string[];
}

export interface DocumentRow {
  id: string;
  title: string;
  filename: string;
  kind: string;
  visibility: "matter" | "firm" | "hr";
  status: "processing" | "ready" | "failed";
  error: string | null;
  version: number;
  created_at: string;
  matter_name: string | null;
  client_name: string | null;
  uploaded_by: string | null;
  speaker_count: string | null;
  needs_ocr: string | null;
  metadata_warnings: number | null;
  fingerprint: string;
  chunks: number;
}

export interface Finding {
  level: "warning" | "info";
  code: string;
  message: string;
}

export interface Inspection {
  type: string;
  metadata: Record<string, unknown>;
  findings: Finding[];
  warnings: number;
  summary: string;
}

export interface Provenance {
  added_by: { id: string; name: string; email: string; role: string } | null;
  received_at: string;
  original_filename: string;
  size_bytes: number;
  sha256: string;
  ip: string | null;
  device: string | null;
  channel: string;
}

export interface IntegrityReport {
  document_id: string;
  title: string;
  version: number;
  intact: boolean;
  summary: string;
  problems: string[];
  fingerprint: string;
  provenance: Provenance | null;
  custody: { at: string; event: "added" | "deleted"; by: string | null; sha256: string; entry: string }[];
  versions: { id: string; version: number; added_at: string; added_by: string | null; fingerprint: string; same_as_this: boolean }[];
  inspection: Inspection | null;
}

export interface VerifyResult {
  fingerprint: string;
  size_bytes: number;
  matches: { document_id: string; title: string; version: number; added_at: string; added_by: string | null; client: string | null; matter: string | null }[];
  compared_with: { document_id: string; title: string; same: boolean } | null;
  inspection: Inspection | null;
  summary: string;
}

export interface ArchiveReport {
  ok: boolean;
  summary: string;
  files_checked: number;
  files_with_problems: { document_id: string; title: string; problems: string[] }[];
  ledger: { ok: boolean; entries: number; latest_hash: string; problems: string[] };
}

export function getToken(): string | null {
  try {
    return window.localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(token: string | null) {
  try {
    if (token) window.localStorage.setItem(TOKEN_KEY, token);
    else window.localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* storage unavailable: stay signed in for this page only */
  }
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function request(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const res = await fetch(`${API_URL}${path}`, { ...init, headers });
  if (res.status === 401 && typeof window !== "undefined" && !path.startsWith("/v1/auth/login")) {
    setToken(null);
    window.location.href = "/login";
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, detail);
  }
  return res;
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await request(path, init);
  return (await res.json()) as T;
}

export async function apiBlob(path: string): Promise<Blob> {
  return (await request(path)).blob();
}

export function formatTime(sec: number | null): string {
  if (sec == null) return "";
  const s = Math.floor(sec);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${r}` : `${m}:${r}`;
}
