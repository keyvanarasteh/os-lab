/**
 * Vulnerabilities (CVE-07): the CVE Lab's matches for the portfolio's stack.
 *
 * Advisory text and banners are untrusted and are rendered as text only. A match
 * is a lead to verify; "not affected" and "accepted risk" need a written reason.
 */
import { useEffect, useRef, useState } from "react";

type Match = {
  domain: string; cve: string; summary?: string; confidence: string; version_verified?: boolean;
  fixed?: string; cvss?: number | null; epss?: number | null; kev?: boolean;
  component: { product: string; name?: string; version: string; evidence?: string };
  risk: { score: number; band: string };
  triage?: { status: string; reason: string; at: string } | null;
};
type Status = {
  ready: boolean; reasons?: string[]; domains: number; components: number; configError?: string;
  store: { records: number };
  sync: { sources: { id: string; label: string; status: string; lastAt: string; lastError: string }[] };
  job: { state: string; errors?: Record<string, string> };
  schedule: { enabled: boolean; hours: number };
};
type Matches = { matches: Match[]; count: number };

const errorText = (error: unknown) => (error instanceof Error ? error.message : String(error));

async function call<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, body === undefined ? { cache: "no-store" } : {
    method: "POST", headers: { "Content-Type": "application/json", "X-OSLab": "1" }, body: JSON.stringify(body)
  });
  const data = (await res.json().catch(() => ({}))) as T & { error?: string };
  if (!res.ok) throw new Error(data.error || `${res.status} ${res.statusText}`);
  return data;
}

function MatchRow({ match, busy, decide }: {
  match: Match; busy: boolean; decide: (match: Match, status: string, reason: string) => Promise<void>;
}) {
  const [reason, setReason] = useState("");
  const urgent = match.risk.band === "now";
  return (
    <li className="py-2">
      <details>
        <summary className="flex cursor-pointer flex-wrap items-center gap-x-2">
          <span className={`font-semibold uppercase ${urgent ? "text-(--iux-danger)" : "text-(--iux-warning)"}`}>{match.risk.band}</span>
          <span dir="ltr" className="font-mono" translate="no">{match.cve}</span>
          <span dir="ltr" translate="no">{match.domain}</span>
          <span dir="ltr" translate="no">{match.component.name || match.component.product} {match.component.version}</span>
          {match.kev ? <span className="text-(--iux-danger)">Exploited in the wild</span> : null}
          {match.version_verified ? null : <span className="text-(--iux-muted-foreground)">Version not proven</span>}
          {match.triage ? <span className="text-(--iux-muted-foreground)" translate="no">{match.triage.status}</span> : null}
        </summary>
        <div className="mt-2 space-y-1 text-(--iux-muted-foreground)">
          <p translate="no">{match.summary}</p>
          <p><span>Risk score</span>: <span dir="ltr">{match.risk.score}</span>{" · "}<span dir="ltr" translate="no">{`CVSS ${match.cvss ?? "—"} · EPSS ${match.epss ?? "—"}`}</span></p>
          <p><span>Match confidence</span>: <span translate="no">{match.confidence}</span></p>
          <p><span>Fixed in</span>: <span dir="ltr" translate="no">{match.fixed || "—"}</span></p>
          {match.component.evidence ? <p><span>Seen in</span>: <span dir="ltr" translate="no">{match.component.evidence}</span></p> : null}
          {match.triage ? (
            <div className="flex flex-wrap items-center gap-2">
              <span translate="no">{match.triage.reason}</span>
              <button type="button" className="iux-btn" data-variant="outline" disabled={busy}
                onClick={() => void decide(match, "open", "")}>Reopen</button>
            </div>
          ) : (
            <div className="flex flex-wrap items-end gap-2">
              <label className="flex min-w-0 flex-1 flex-col gap-1">
                <span>Reason (at least 10 characters)</span>
                <input className="iux-input" value={reason} maxLength={500} onChange={(event) => setReason(event.target.value)} />
              </label>
              <button type="button" className="iux-btn" data-variant="outline" disabled={busy || reason.trim().length < 10}
                onClick={() => void decide(match, "not-affected", reason)}>Not affected</button>
              <button type="button" className="iux-btn" data-variant="outline" disabled={busy || reason.trim().length < 10}
                onClick={() => void decide(match, "accepted-risk", reason)}>Accept the risk</button>
            </div>
          )}
        </div>
      </details>
    </li>
  );
}

export function CvePanel({ onChanged }: { onChanged?: () => void }) {
  const [status, setStatus] = useState<Status | null>(null);
  const [data, setData] = useState<Matches | null>(null);
  const [error, setError] = useState("");
  const [domain, setDomain] = useState("");
  const [showTriaged, setShowTriaged] = useState(false);
  const [busy, setBusy] = useState(false);
  const wasRunning = useRef(false);

  const load = async () => {
    try {
      const [nextStatus, nextData] = await Promise.all([
        call<Status>("/api/websec/cve/status"), call<Matches>("/api/websec/cve/matches")
      ]);
      setStatus(nextStatus);
      setData(nextData);
      setError("");
    } catch (reason) {
      setError(errorText(reason));
    }
  };
  useEffect(() => { void load(); }, []);

  const running = status?.job.state === "running";
  useEffect(() => {
    if (!running) {
      if (wasRunning.current) { wasRunning.current = false; void load(); onChanged?.(); }
      return;
    }
    wasRunning.current = true;
    const timer = window.setInterval(() => {
      call<Status>("/api/websec/cve/status").then(setStatus).catch((reason) => setError(errorText(reason)));
    }, 3000);
    return () => window.clearInterval(timer);
  }, [running]);

  const act = async (path: string, body: unknown) => {
    setBusy(true);
    try {
      await call(path, body);
      await load();
      onChanged?.();
    } catch (reason) {
      setError(errorText(reason));
    } finally {
      setBusy(false);
    }
  };

  const exportCsv = async () => {
    try {
      const file = await call<{ filename: string; body: string }>("/api/websec/cve/export?format=csv");
      const url = URL.createObjectURL(new Blob([file.body], { type: "text/csv" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = file.filename;
      link.click();
      URL.revokeObjectURL(url);
    } catch (reason) {
      setError(errorText(reason));
    }
  };

  if (!status || !data) {
    return error
      ? <p role="alert" className="text-sm text-(--iux-danger)"><span>The CVE Lab is unavailable.</span> {error}</p>
      : <p role="status" className="text-sm text-(--iux-muted-foreground)">Loading vulnerabilities…</p>;
  }
  const domains = [...new Set(data.matches.map((match) => match.domain))];
  const shown = data.matches.filter((match) => (!domain || match.domain === domain) && (showTriaged || !match.triage));
  const failed = Object.entries(status.job.errors ?? {});

  return (
    <div className="space-y-3 text-sm">
      <p className="text-xs text-(--iux-muted-foreground)">
        Reads public advisory services and the recorded stack of your domains. It sends nothing to your sites.
      </p>
      <p className="text-xs">
        <span dir="ltr" className="tabular-nums">{status.store.records}</span> <span>advisories stored</span> ·{" "}
        <span dir="ltr" className="tabular-nums">{status.components}</span> <span>stack components</span>
      </p>
      {(status.reasons ?? []).map((reason) => <p key={reason} className="text-xs text-(--iux-warning)">{reason}</p>)}
      {status.configError ? <p role="alert" className="text-xs text-(--iux-warning)">{status.configError}</p> : null}
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <button type="button" className="iux-btn" data-variant="primary" disabled={busy || running}
          onClick={() => void act("/api/websec/cve/sync", {})}>{running ? "Syncing…" : "Sync advisories"}</button>
        <label className="flex items-center gap-1">
          <input type="checkbox" checked={status.schedule.enabled} disabled={busy}
            onChange={(event) => void act("/api/websec/cve/schedule", { enabled: event.target.checked, hours: status.schedule.hours })} />
          <span>Sync once a day while the app runs</span>
        </label>
        <button type="button" className="iux-btn" data-variant="outline" onClick={() => void exportCsv()}>Export CSV</button>
      </div>
      {failed.map(([source, message]) => (
        <p key={source} role="alert" className="text-xs text-(--iux-danger)" translate="no">{source}: {message}</p>
      ))}
      <details className="text-xs">
        <summary className="cursor-pointer text-(--iux-muted-foreground)">Sources</summary>
        <ul className="mt-1 space-y-0.5">
          {status.sync.sources.map((source) => (
            <li key={source.id} className="flex flex-wrap gap-x-2">
              <span translate="no">{source.label}</span>
              <span translate="no">{source.status}</span>
              <span className="text-(--iux-muted-foreground)" dir="ltr">{source.lastAt}</span>
            </li>
          ))}
        </ul>
      </details>
      <div className="flex flex-wrap items-center gap-3 text-xs">
        <label className="flex items-center gap-1">
          <span className="text-(--iux-muted-foreground)">Domain</span>
          <select className="iux-input" value={domain} onChange={(event) => setDomain(event.target.value)}>
            <option value="">All domains</option>
            {domains.map((value) => <option key={value} value={value}>{value}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-1">
          <input type="checkbox" checked={showTriaged} onChange={(event) => setShowTriaged(event.target.checked)} />
          <span>Show decided matches</span>
        </label>
      </div>
      {shown.length ? (
        <ul className="divide-y divide-(--iux-border) text-xs">
          {shown.map((match) => (
            <MatchRow key={`${match.domain}|${match.cve}|${match.component.product}|${match.component.version}`}
              match={match} busy={busy}
              decide={(item, next, reason) => act("/api/websec/cve/triage", { host: item.domain, cve: item.cve, status: next, reason })} />
          ))}
        </ul>
      ) : <p className="text-(--iux-muted-foreground)">No advisory matches the recorded stack.</p>}
      {data.count > data.matches.length ? (
        <p className="text-xs text-(--iux-muted-foreground)">Only the most urgent matches are listed. The export carries all of them.</p>
      ) : null}
      {error ? <p role="alert" className="text-xs text-(--iux-danger)">{error}</p> : null}
    </div>
  );
}
