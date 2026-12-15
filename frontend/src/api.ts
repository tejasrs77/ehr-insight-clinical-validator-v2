export type User = { id: string; username: string; role: "admin" | "clinician" | "auditor"; demo_workspace?: boolean };
export type Session = { access_token: string; user: User };
export type AuthMode = { public_demo: boolean; answering: string };
export type BundledSample = { id: string; filename: string; kind: string; title: string; description: string; mime: string };
export type Patient = { id: string; label: string };
export type ChartDocument = { id: string; name: string; kind: string; version: number; patient_id: string; status: string; page_count: number; review: boolean; pages?: Page[] };
export type Page = { number: number; text: string; method: string; confidence: number | null; review: boolean; tables?: string[][][] };
export type Citation = { id: string; document_id: string | null; document: string; page: number | null; section: string; start: number; end: number; snippet: string; version: number };
export type Response = { status: string; llm_response: string; citations: Citation[]; uncertainty: string[]; review_required: boolean; mode: string };
export type TimelineEvent = { kind: string; date: string | null; label: string; document_id: string; workflow_id?: string };
export type Entity = { kind: string; name: string; recorded_on: string | null; value?: string; unit?: string; citation_id: string; confidence: string };
export type Finding = { code: string; message: string; citations: string[] };
export type Workflow = {
  id: string; document_id: string; patient_id: string; status: string; created_at: string;
  report?: { summary: string; entities: Entity[]; findings: Finding[]; evidence: Citation[]; duration_ms: number; review_status: string };
  reviews?: { decision: string; notes: string; reviewer_id: string; reviewed_at?: string }[];
};

export class RequestError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export async function request<T>(path: string, token?: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  if (token) headers.set("Authorization", "Bearer " + token);
  if (init?.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const response = await fetch("/api/v1" + path, { ...init, headers, credentials: "same-origin", cache: "no-store" });
  if (!response.ok) {
    const detail = await response.json().catch(() => ({}));
    throw new RequestError(response.status, typeof detail.detail === "string" ? detail.detail : "The request failed.");
  }
  return response.json() as Promise<T>;
}

export function chartPath(id: string, suffix = "") {
  return "/patients/" + encodeURIComponent(id) + suffix;
}

export function label(value: string) {
  return value.replaceAll("_", " ").replace(/^./, (first) => first.toUpperCase());
}

export function timelineSearch(kind: string, after: string, before: string) {
  const query = new URLSearchParams();
  if (kind) query.set("kind", kind);
  if (after) query.set("after", after);
  if (before) query.set("before", before);
  return query.size ? "?" + query.toString() : "";
}
