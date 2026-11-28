/**
 * The Domains row of the Web Sec Lab workbench (WSD-05).
 *
 * The list an owner is responsible for: what each domain is, whether ownership is
 * proven, whether intrusive checks are authorized, what stack a scan found, and
 * what the scheduler last saw. Adding a domain only works for a host the scope
 * covers, and only a proof the lab issued (prefix ``oslab-websec-``) can verify it —
 * both rules live in the engine store, and this panel only shows what it answers.
 */
import { useEffect, useState } from "react";
import { CopyButton } from "../../components/ui";
import {
  portfolioApi,
  type WebSecDomain,
  type WebSecImportReport,
  type WebSecPortfolio,
  type WebSecPortfolioResult,
  type WebSecProof,
  type WebSecStackComponent
} from "./portfolio-client";

const errorText = (error: unknown) => (error instanceof Error ? error.message : String(error));
const ENVIRONMENTS = ["production", "staging", "development", "internal"] as const;
const METHODS = ["dns-txt", "well-known"] as const;

/** The scheduler's per-check facts; `portfolio-client.ts` cannot be extended right now. */
type CheckState = { lastRun?: number; status?: string; error?: string; enabled?: boolean; every?: string; due?: number | null };
const checkState = (domain: WebSecDomain, checkId: string): CheckState =>
  (domain.summary?.checks?.[checkId] ?? {}) as CheckState;

function when(seconds?: number | null): string {
  if (!seconds) return "never";
  return new Date(seconds * 1000).toLocaleString();
}

function StackChips({ title, entries }: { title: string; entries: WebSecStackComponent[] }) {
  const list = entries ?? [];
  if (!list.length) return null;
  const shown = list.slice(0, 6);
  return (
    <div className="flex flex-wrap items-center gap-1">
      <span className="text-[10px] uppercase text-(--iux-muted-foreground)">{title}</span>
      {shown.map((entry) => (
        <span key={`${entry.product}-${entry.version}-${entry.source}`}
          title={[entry.evidence, entry.cpe, entry.purl].filter(Boolean).join(" · ")}
          className="rounded border border-(--iux-border) px-1.5 py-0.5 font-mono text-[10px]" translate="no">
          {entry.name || entry.product}{entry.version ? ` ${entry.version}` : ""}
        </span>
      ))}
      {list.length > shown.length ? (
        <span className="text-[10px] text-(--iux-muted-foreground)">+{list.length - shown.length}</span>
      ) : null}
    </div>
  );
}

function Expiry({ value, word }: { value?: { daysLeft?: number | null; title?: string }; word: string }) {
  const days = value?.daysLeft;
  if (days === undefined || days === null) return <span className="text-(--iux-muted-foreground)">—</span>;
  const tone = days <= 7 ? "text-(--iux-danger)" : days <= 30 ? "text-(--iux-warning)" : "text-(--iux-muted-foreground)";
  return <span className={tone} title={value?.title}>{word} {days} d</span>;
}

type Draft = { label: string; environment: string; owner: string; tags: string; notes: string };

const emptyDraft: Draft = { label: "", environment: "production", owner: "", tags: "", notes: "" };

export function DomainsPanel({ reloadKey, onChanged }: { reloadKey?: number; onChanged?: () => void }) {
  const [portfolio, setPortfolio] = useState<WebSecPortfolio | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [failure, setFailure] = useState("");
  const [notice, setNotice] = useState("");
  const [host, setHost] = useState("");
  const [draft, setDraft] = useState<Draft>(emptyDraft);
  const [editing, setEditing] = useState("");
  const [removing, setRemoving] = useState("");
  const [unverifying, setUnverifying] = useState("");
  const [proof, setProof] = useState<WebSecProof | null>(null);
  const [proofMethod, setProofMethod] = useState<(typeof METHODS)[number]>("dns-txt");
  const [proofValue, setProofValue] = useState("");
  const [verifyNote, setVerifyNote] = useState<{ host: string; ok: boolean; text: string } | null>(null);
  const [imported, setImported] = useState<WebSecImportReport | null>(null);
  const [checking, setChecking] = useState("");
  const [showChecks, setShowChecks] = useState(false);

  const load = () => {
    portfolioApi.list()
      .then((value) => {
        setPortfolio({ ...value, domains: value.domains ?? [] });
        setError("");
      })
      .catch((reason) => setError(errorText(reason)));
  };

  useEffect(load, [reloadKey]);

  const act = async (name: string, work: () => Promise<WebSecPortfolioResult | void>, done?: () => void) => {
    setBusy(name);
    setFailure("");
    setNotice("");
    try {
      await work();
      done?.();
      load();
    } catch (reason) {
      setFailure(errorText(reason));
    } finally {
      setBusy("");
    }
  };

  const domains = portfolio?.domains ?? [];
  const add = () => {
    const payload: Record<string, unknown> = {
      action: editing ? "update" : "add",
      host: host.trim(),
      label: draft.label.trim() || undefined,
      environment: draft.environment,
      owner: draft.owner.trim(),
      notes: draft.notes.trim(),
      tags: draft.tags.split(",").map((tag) => tag.trim()).filter(Boolean)
    };    void act(editing ? `edit-${host}` : `add-${host}`, async () => {
      const result = await portfolioApi.save(payload);
      setNotice(editing ? `Updated ${host.trim()}.` : `Added ${host.trim()} to the portfolio.`);
      onChanged?.();
      return result;
    }, () => {
      setHost("");
      setDraft(emptyDraft);
      setEditing("");
    });
  };

  const edit = (domain: WebSecDomain) => {
    setEditing(domain.host);
    setHost(domain.host);
    setDraft({ label: domain.label, environment: domain.environment, owner: domain.owner,
      tags: (domain.tags ?? []).join(", "), notes: domain.notes });
    setFailure("");
    setNotice("");
  };

  const issueProof = (target: string, method: (typeof METHODS)[number]) => {
    setProof(null);
    setProofValue("");
    setVerifyNote(null);
    void act(`proof-${target}`, async () => {
      const result = await portfolioApi.save({ action: "verify", host: target, method });
      if (result.proof) setProof(result.proof);
      return result;
    });
  };

  const checkProof = (target: string) => {
    if (!proof) return;
    setVerifyNote(null);
    void act(`check-${target}`, async () => {
      const result = await portfolioApi.save({ action: "verify", host: target, method: proof.method,
        check: true, value: proofValue.trim() });
      const ok = Boolean(result.verified);
      setVerifyNote({ host: target, ok, text: ok
        ? `Verified through ${result.method} at ${result.location}.`
        : `Not verified yet: ${result.reason || "the proof was not found"}` });
      if (ok) {
        setProof(null);
        setProofValue("");
        onChanged?.();
      }
      return result;
    });
  };

  const checkDomain = (target: string) => {
    const before = domainByName(target)?.summary?.lastRun ?? null;
    setChecking(target);
    void act(`check-${target}`, async () => {
      const result = await portfolioApi.save({ action: "check", host: target });
      setNotice(`Checking every enabled check of ${target} now; the timeline fills in when it finishes.`);
      void waitForRun(target, before);
      return result;
    });
  };

  const waitForRun = async (target: string, before: number | null) => {
    for (let attempt = 0; attempt < 90; attempt += 1) {
      await new Promise((resolve) => window.setTimeout(resolve, 2000));
      try {
        const next = await portfolioApi.list();
        setPortfolio({ ...next, domains: next.domains ?? [] });
        const run = domainByName(target, next.domains ?? [])?.summary?.lastRun ?? null;
        if (run !== null && run !== before) break;
      } catch {
        break;
      }
    }
    setChecking("");
    onChanged?.();
  };

  const domainByName = (target: string, list: WebSecDomain[] = domains) =>
    list.find((entry) => entry.host === target);

  const setActive = (target: string, enable: boolean) => {
    void act(`active-${target}`, async () => {
      const result = await portfolioApi.save({ action: "active", host: target, enable });
      setNotice(enable ? `Intrusive checks authorized for ${target}.` : `Intrusive checks are off for ${target}.`);
      onChanged?.();
      return result;
    });
  };

  const importFrom = (source: "scope" | "monitor") => {
    setImported(null);
    void act(`import-${source}`, async () => {
      const result = await portfolioApi.save({ action: "import", source });
      setImported(result);
      onChanged?.();
      return result;
    });
  };

  if (!portfolio && error) {
    return (
      <div className="space-y-2 text-sm">
        <p role="alert" className="text-(--iux-danger)"><span>The portfolio could not be loaded.</span> {error}</p>
        <button type="button" className="iux-btn" data-variant="outline" onClick={load}>Try again</button>
      </div>
    );
  }
  if (!portfolio) return <p role="status" className="text-sm text-(--iux-muted-foreground)">Loading the portfolio…</p>;

  return (
    <div className="space-y-4 text-sm">
      {portfolio.scheduleError ? (
        <p role="alert" className="text-xs text-(--iux-warning)">{portfolio.scheduleError}</p>
      ) : null}
      <p className="text-xs text-(--iux-muted-foreground)">
        A domain here still has to be covered by the declared scope. Verification proves ownership and is
        the only way to turn intrusive checks on; every check stays passive until then.
      </p>

      {domains.length ? (
        <div className="overflow-x-auto">
          <table className="w-full text-start text-xs">
            <thead>
              <tr className="text-(--iux-muted-foreground)">
                <th className="py-1 text-start">Domain</th>
                <th className="text-start">Verified</th>
                <th className="text-start">Intrusive</th>
                <th className="text-start">Last check</th>
                <th className="text-start">Certificate</th>
                <th className="text-start">Registration</th>
                <th className="text-start">Stack</th>
                <th><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {domains.map((domain) => {
                const summary = domain.summary;
                const open = summary?.signals ?? [];
                return (
                  <tr key={domain.host} className="border-t border-(--iux-border) align-top">
                    <td className="py-2 pe-2">
                      <span dir="ltr" className="font-mono break-all font-medium" translate="no">{domain.host}</span>
                      <span className="block text-(--iux-muted-foreground)">{domain.label} · {domain.environment}</span>
                      {domain.tags?.length ? <span className="block text-[10px] text-(--iux-muted-foreground)">{domain.tags.join(" · ")}</span> : null}
                      {open.length ? (
                        <span className="mt-1 block text-[10px] text-(--iux-warning)" translate="no">
                          {open.map((signal) => signal.title).join("; ")}
                        </span>
                      ) : null}
                    </td>
                    <td>
                      {domain.verified ? (
                        <span className="text-(--iux-success)" title={domain.verified.at} translate="no">
                          {domain.verified.method}
                        </span>
                      ) : <span className="text-(--iux-muted-foreground)">no</span>}
                    </td>
                    <td>
                      <label className="flex items-center gap-1">
                        <input type="checkbox" checked={domain.activeAuthorized} disabled={busy !== "" || !domain.verified}
                          aria-label={`Authorize intrusive checks for ${domain.host}`}
                          onChange={(event) => setActive(domain.host, event.target.checked)} />
                        <span className="text-[10px] text-(--iux-muted-foreground)">
                          {domain.verified ? "authorized" : "verify first"}
                        </span>
                      </label>
                    </td>
                    <td>
                      <span>{when(summary?.lastRun)}</span>
                      {summary?.grade ? <span className="ms-1 font-semibold">{summary.grade}</span> : null}
                      {summary?.status === "error" ? (
                        <span className="block text-(--iux-danger)" translate="no">{summary.error}</span>
                      ) : null}
                    </td>
                    <td><Expiry value={summary?.certificate} word="expires in" /></td>
                    <td><Expiry value={summary?.registration} word="expires in" /></td>
                    <td className="min-w-40 space-y-1">
                      <StackChips title="detected" entries={domain.stack?.detected ?? []} />
                      <StackChips title="declared" entries={domain.stack?.declared ?? []} />
                      {!(domain.stack?.detected ?? []).length && !(domain.stack?.declared ?? []).length ? (
                        <span className="text-(--iux-muted-foreground)">not detected yet</span>
                      ) : null}
                    </td>
                    <td className="py-2">
                      <div className="flex flex-wrap justify-end gap-1">
                        <button type="button" className="iux-btn" data-variant="ghost" onClick={() => edit(domain)}>Edit</button>
                        <button type="button" className="iux-btn" data-variant="outline"
                          disabled={busy !== "" || checking === domain.host}
                          onClick={() => checkDomain(domain.host)}>
                          {checking === domain.host ? "Checking…" : "Test everything"}
                        </button>
                        {domain.verified ? (
                          unverifying === domain.host ? (
                            <>
                              <button type="button" className="iux-btn" data-variant="primary" disabled={busy !== ""}
                                onClick={() => void act(`unverify-${domain.host}`, async () => {
                                  const result = await portfolioApi.save({ action: "unverify", host: domain.host });
                                  setNotice(`Verification withdrawn for ${domain.host}; intrusive checks are off.`);
                                  onChanged?.();
                                  return result;
                                }, () => setUnverifying(""))}>
                                Confirm unverify
                              </button>
                              <button type="button" className="iux-btn" data-variant="outline" onClick={() => setUnverifying("")}>Cancel</button>
                            </>
                          ) : (
                            <button type="button" className="iux-btn" data-variant="ghost" onClick={() => setUnverifying(domain.host)}>Unverify</button>
                          )
                        ) : (
                          <button type="button" className="iux-btn" data-variant="outline" disabled={busy !== ""}
                            onClick={() => issueProof(domain.host, proofMethod)}>Issue proof</button>
                        )}
                        {removing === domain.host ? (
                          <>
                            <button type="button" className="iux-btn" data-variant="primary" disabled={busy !== ""}
                              onClick={() => void act(`remove-${domain.host}`, async () => {
                                const result = await portfolioApi.save({ action: "remove", host: domain.host });
                                setNotice(`Removed ${domain.host}.`);
                                onChanged?.();
                                return result;
                              }, () => setRemoving(""))}>
                              Confirm removal
                            </button>
                            <button type="button" className="iux-btn" data-variant="outline" onClick={() => setRemoving("")}>Cancel</button>
                          </>
                        ) : (
                          <button type="button" className="iux-btn" data-variant="ghost" onClick={() => setRemoving(domain.host)}>Remove</button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : <p className="text-(--iux-muted-foreground)">No domain yet. Add one below, or import the scope or the monitor's targets.</p>}

      {domains.length ? (
        <details className="text-xs" onToggle={(event) => setShowChecks(event.currentTarget.open)}>
          <summary className="cursor-pointer text-(--iux-muted-foreground)">Checks and timeline</summary>
          <div className="mt-2 space-y-3">
            {(showChecks ? domains : []).map((domain) => {
              const timeline = domain.summary?.timeline ?? [];
              return (
                <div key={domain.host}>
                  <p className="font-medium" dir="ltr" translate="no">{domain.host}</p>
                  <ul className="mt-1 grid gap-1 sm:grid-cols-2">
                    {Object.entries(domain.checks ?? {}).map(([checkId, setting]) => {
                      const state = checkState(domain, checkId);
                      return (
                        <li key={checkId} className="flex flex-wrap items-center gap-x-2">
                          <span className="font-mono" translate="no">{checkId}</span>
                          <span className={setting.enabled ? "" : "text-(--iux-muted-foreground)"}>
                            {setting.enabled ? setting.every : "off"}
                          </span>
                          <span className="text-(--iux-muted-foreground)">{state.status || "not run"}</span>
                          {state.due ? <span className="text-(--iux-muted-foreground)">next {when(state.due)}</span> : null}
                        </li>
                      );
                    })}
                  </ul>
                  {timeline.length ? (
                    <ol className="mt-1 space-y-0.5 text-(--iux-muted-foreground)">
                      {timeline.slice(0, 6).map((entry, index) => (
                        <li key={`${entry.at}-${index}`} className="flex flex-wrap gap-x-2">
                          <span>{when(entry.at)}</span>
                          <span className={entry.status === "error" ? "text-(--iux-danger)" : ""}>{entry.status}</span>
                          {entry.grade ? <span>{entry.grade}</span> : null}
                          <span translate="no">{(entry.checks ?? []).join(", ")}</span>
                          {(entry.signals ?? []).length ? <span translate="no">{(entry.signals ?? []).join(", ")}</span> : null}
                        </li>
                      ))}
                    </ol>
                  ) : <p className="text-(--iux-muted-foreground)">No scheduled run yet.</p>}
                </div>
              );
            })}
          </div>
        </details>
      ) : null}

      <div className="flex flex-wrap items-center gap-2">
        <label className="flex items-center gap-1 text-xs">
          <span className="text-(--iux-muted-foreground)">Proof method</span>
          <select className="iux-input" value={proofMethod} onChange={(event) => setProofMethod(event.target.value as (typeof METHODS)[number])}>
            {METHODS.map((method) => <option key={method} value={method}>{method}</option>)}
          </select>
        </label>
        <button type="button" className="iux-btn" data-variant="outline" disabled={busy !== ""} onClick={() => importFrom("scope")}>
          Import from scope
        </button>
        <button type="button" className="iux-btn" data-variant="outline" disabled={busy !== ""} onClick={() => importFrom("monitor")}>
          Import from monitor
        </button>
      </div>

      {imported ? (
        <div role="status" className="rounded border border-(--iux-border) p-2 text-xs">
          <ul className="flex flex-wrap gap-x-3">
            <li><span dir="ltr" className="tabular-nums">{imported.added ?? 0}</span> <span>added</span></li>
            <li><span dir="ltr" className="tabular-nums">{imported.merged ?? 0}</span> <span>merged</span></li>
            <li><span dir="ltr" className="tabular-nums">{imported.refused?.length ?? 0}</span> <span>refused</span></li>
          </ul>
          {imported.refused?.length ? (
            <ul className="mt-1 space-y-0.5 text-(--iux-muted-foreground)">
              {imported.refused.slice(0, 8).map((entry) => (
                <li key={entry.host}><span dir="ltr" translate="no">{entry.host}</span>: {entry.reason}</li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}

      {proof ? (
        <section aria-label="Ownership proof" className="space-y-2 rounded border border-(--iux-border) p-3">
          <h3 className="text-xs font-semibold">Publish this proof for <span dir="ltr" translate="no">{proof.host}</span></h3>
          <p className="text-xs text-(--iux-muted-foreground)">{proof.instruction}</p>
          <p className="flex flex-wrap items-center gap-2 text-xs">
            <span className="text-(--iux-muted-foreground)">Location</span>
            <span dir="ltr" className="font-mono break-all" translate="no">{proof.location}</span>
            <CopyButton text={proof.value} />
          </p>
          <p className="rounded bg-(--iux-bg) p-2 font-mono text-xs break-all" dir="ltr" translate="no">{proof.value}</p>
          <div className="flex flex-wrap items-end gap-2">
            <label className="flex min-w-0 flex-1 flex-col gap-1">
              <span className="text-xs text-(--iux-muted-foreground)">The value you published</span>
              <input className="iux-input font-mono" dir="ltr" value={proofValue}
                onChange={(event) => setProofValue(event.target.value)} />
            </label>
            <button type="button" className="iux-btn" data-variant="primary"
              disabled={busy !== "" || proofValue.trim().length < 8} onClick={() => checkProof(proof.host)}>
              Check the proof
            </button>
          </div>
          <p className="text-xs text-(--iux-muted-foreground)">
            Only a value this lab issued (it starts with oslab-websec-) counts; a wildcard record or a
            catch-all page cannot verify a domain.
          </p>
        </section>
      ) : null}

      {verifyNote ? (
        <p role={verifyNote.ok ? "status" : "alert"} className={`text-xs ${verifyNote.ok ? "text-(--iux-success)" : "text-(--iux-danger)"}`}>
          <span dir="ltr" translate="no">{verifyNote.host}</span>: {verifyNote.text}
        </p>
      ) : null}

      <form className="space-y-2" onSubmit={(event) => { event.preventDefault(); add(); }}>
        <h3 className="text-xs font-semibold">{editing ? `Edit ${editing}` : "Add a domain"}</h3>
        <div className="grid gap-2 sm:grid-cols-2">
          <label className="flex min-w-0 flex-col gap-1">
            <span className="text-xs text-(--iux-muted-foreground)">Host</span>
            <input className="iux-input font-mono" dir="ltr" value={host} required disabled={!!editing}
              placeholder="example.test" spellCheck={false} onChange={(event) => setHost(event.target.value)} />
          </label>
          <label className="flex min-w-0 flex-col gap-1">
            <span className="text-xs text-(--iux-muted-foreground)">Label</span>
            <input className="iux-input" value={draft.label}
              onChange={(event) => setDraft({ ...draft, label: event.target.value })} />
          </label>
          <label className="flex min-w-0 flex-col gap-1">
            <span className="text-xs text-(--iux-muted-foreground)">Environment</span>
            <select className="iux-input" value={draft.environment}
              onChange={(event) => setDraft({ ...draft, environment: event.target.value })}>
              {ENVIRONMENTS.map((value) => <option key={value} value={value}>{value}</option>)}
            </select>
          </label>
          <label className="flex min-w-0 flex-col gap-1">
            <span className="text-xs text-(--iux-muted-foreground)">Owner</span>
            <input className="iux-input" value={draft.owner} placeholder="web team"
              onChange={(event) => setDraft({ ...draft, owner: event.target.value })} />
          </label>
          <label className="flex min-w-0 flex-col gap-1">
            <span className="text-xs text-(--iux-muted-foreground)">Tags</span>
            <input className="iux-input" value={draft.tags} placeholder="ecommerce"
              onChange={(event) => setDraft({ ...draft, tags: event.target.value })} />
          </label>
          <label className="flex min-w-0 flex-col gap-1">
            <span className="text-xs text-(--iux-muted-foreground)">Notes</span>
            <input className="iux-input" value={draft.notes}
              onChange={(event) => setDraft({ ...draft, notes: event.target.value })} />
          </label>
        </div>
        <p className="text-xs text-(--iux-muted-foreground)">The host must already be covered by the declared scope.</p>
        <div className="flex flex-wrap gap-2">
          <button type="submit" className="iux-btn" data-variant="primary" disabled={busy !== "" || !host.trim()}>
            {editing ? "Save changes" : "Add domain"}
          </button>
          {editing ? (
            <button type="button" className="iux-btn" data-variant="outline"
              onClick={() => { setEditing(""); setHost(""); setDraft(emptyDraft); }}>Cancel</button>
          ) : null}
        </div>
      </form>

      {failure ? <p role="alert" className="text-xs text-(--iux-danger)">{failure}</p> : null}
      {notice ? <p role="status" className="text-xs text-(--iux-muted-foreground)">{notice}</p> : null}
    </div>
  );
}
