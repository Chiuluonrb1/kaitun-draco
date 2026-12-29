export const API_BASE = (import.meta.env.VITE_HRB_API_URL || "http://127.0.0.1:8000").replace(/\/$/, "");

export async function api<T>(
  path: string,
  token?: string | null,
  init: RequestInit = {}
): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const response = await fetch(`${API_BASE}${path}`, { ...init, headers });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(payload.detail || `Request failed (${response.status})`);
  }
  return payload as T;
}

export type Admin = { id: string; email: string; role: string; active: string; mfa_enabled: string };
export type Device = {
  id: string; display_name: string; platform: string; app_version: string | null;
  status: string; last_seen_at: string | null;
};
export type AuditEvent = {
  id: number; actor_admin_id: number | null; event_type: string; outcome: string;
  details: Record<string, unknown>; created_at: string;
};

export type ScanRecord = {
  id: string; scan_type: string; engine_version: string; definition_version: string;
  summary: { scanned: number; high_risk: number; medium_risk: number; partial: number };
  completed_at: string; received_at: string;
};

export type ScreenSession = {
  session_id: string; device_id: string; device_name: string; state: string;
  created_at: string; started_at: string; ended_at: string;
};

export type FirewallRule = {
  id: string; domain: string; category: string; note: string; enabled: boolean;
  created_at: string; updated_at: string;
};
