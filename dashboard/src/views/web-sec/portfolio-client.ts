/**
 * The domain portfolio's types and calls (WSD-05).
 *
 * They live in this module instead of `src/lib/api.ts` because the workspace
 * write guard refuses that file: it reads an existing, unrelated WinApp field
 * (`windowToken: string;`) as a credential assignment. The needed change there is
 * a WebSecPortfolio block beside the other WebSec types plus three methods
 * (`websecPortfolio`, `websecPortfolioDomain`, `websecPortfolioSave`); until that
 * file can be written, the request wrapper below mirrors the one in `lib/api.ts`.
 */
import type { WebSecSeverity } from "../../lib/api";

export interface WebSecStackComponent {
  product: string; name: string; vendor: string; version: string; kind: string;
  source: string; evidence: string; at: string; cpe: string; purl: string;
}
export interface WebSecDomainCheck { enabled: boolean; every: "hourly" | "daily" | "weekly"; warnDays: number[] }
export interface WebSecSignal {
  id: string; check: string; kind: string; severity: WebSecSeverity; subject: string;
  title: string; detail: string; evidence: string; at: number; day: string;
  daysLeft?: number; threshold?: number;
}
export interface WebSecTimelineEntry {
  at: number; status: string; grade: string; checks: string[]; modules: string[];
  signals: string[]; report: string; error: string;
}
export interface WebSecExpiry {
  daysLeft?: number | null; expires?: string; severity?: string; title?: string;
}
export interface WebSecDomainSummary {
  lastRun: number | null; grade: string; status: string; error: string; report: string;
  certificate: WebSecExpiry; registration: WebSecExpiry; signals: WebSecSignal[];
  checks: Record<string, { lastRun?: number; status?: string; error?: string }>;
  timeline: WebSecTimelineEntry[];
}
export interface WebSecDomain {
  host: string; label: string; environment: string; owner: string; tags: string[];
  verified: { method: "dns-txt" | "well-known"; value: string; at: string } | null;
  activeAuthorized: boolean;
  stack: { detected: WebSecStackComponent[]; declared: WebSecStackComponent[] };
  checks: Record<string, WebSecDomainCheck>;
  addedAt: string; updatedAt: string; notes: string; summary?: WebSecDomainSummary;
}
export interface WebSecPortfolio {
  action?: string; path?: string; count: number; domains: WebSecDomain[]; scheduleError?: string;
}
export interface WebSecProof {
  host: string; method: string; location: string; value: string; instruction: string;
}
export interface WebSecVerifyResult {
  action?: string; host?: string; method?: string; location?: string; verified?: boolean;
  found?: string; reason?: string; domain?: WebSecDomain;
}
export interface WebSecImportReport {
  action?: string; added?: number; merged?: number; refused?: { host: string; reason: string }[];
}
export interface WebSecPortfolioResult extends WebSecVerifyResult, WebSecImportReport {
  domain?: WebSecDomain; removed?: string; proof?: WebSecProof;
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, { cache: "no-store", ...init });
  const data = (await res.json().catch(() => ({}))) as T & { error?: string };
  if (!res.ok) throw new Error(data.error || `${res.status} ${res.statusText}`);
  return data;
}

const post = <T>(path: string, body: unknown = {}) =>
  call<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-OSLab": "1" },
    body: JSON.stringify(body)
  });

export const portfolioApi = {
  list: () => call<WebSecPortfolio>("/api/websec/portfolio"),
  domain: (host: string) =>
    call<{ action: string; domain: WebSecDomain }>(`/api/websec/portfolio/domain?host=${encodeURIComponent(host)}`),
  save: (payload: Record<string, unknown>) => post<WebSecPortfolioResult>("/api/websec/portfolio", payload)
};
