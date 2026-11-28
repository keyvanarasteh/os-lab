/**
 * The declared test scope: what the lab may touch, and the only place a person widens it.
 * Adding a host always asks who authorized testing it; no agent tool can do this
 * (lat.md/web-sec.md).
 */
import { useState } from "react";
import { api, type WebSecScope } from "../../lib/api";

const errorText = (error: unknown) => (error instanceof Error ? error.message : String(error));

export function ScopePanel({ scope, error, onChange }: {
  scope: WebSecScope | null;
  error: string;
  onChange: (scope: WebSecScope) => void;
}) {
  const [hostsText, setHostsText] = useState("");
  const [statement, setStatement] = useState("");
  const [removing, setRemoving] = useState("");
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState("");

  if (!scope) {
    return error
      ? <p role="alert" className="text-sm text-(--iux-danger)"><span>The scope could not be loaded.</span> {error}</p>
      : <p role="status" className="text-sm text-(--iux-muted-foreground)">Loading the scope…</p>;
  }
  const wanted = hostsText.split(/[\s,]+/).map((host) => host.trim()).filter(Boolean);

  const change = async (action: () => Promise<WebSecScope>, done: () => void) => {
    setBusy(true);
    setFailure("");
    try {
      onChange(await action());
      done();
    } catch (reason) {
      setFailure(errorText(reason));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-3 text-sm">
      {scope.starter ? <p>os-lab created this scope. It covers only this computer.</p> : null}
      {scope.error ? <p role="alert" className="text-(--iux-danger)" translate="no">{scope.error}</p> : null}
      {scope.readOnlyReason ? <p role="status" className="text-(--iux-muted-foreground)" translate="no">{scope.readOnlyReason}</p> : null}
      <p className="text-xs text-(--iux-muted-foreground)">
        <span>Scope file</span> <span dir="ltr" className="font-mono break-all" translate="no">{scope.path}</span>
        {scope.expires ? <> · <span>expires</span> <span dir="ltr">{scope.expires}</span></> : null}
      </p>
      {scope.hosts.length ? (
        <ul aria-label="Allowed hosts" className="divide-y divide-(--iux-border)">
          {scope.hosts.map((host) => (
            <li key={host} className="flex flex-wrap items-center gap-2 py-1.5">
              <span dir="ltr" className="font-mono break-all" translate="no">{host}</span>
              {scope.editable ? (
                <span className="ms-auto flex gap-2">
                  {removing === host ? (
                    <>
                      <button type="button" className="iux-btn" data-variant="primary" disabled={busy}
                        onClick={() => void change(() => api.websecRemoveScopeHost(host), () => setRemoving(""))}>
                        Confirm removal
                      </button>
                      <button type="button" className="iux-btn" data-variant="outline" onClick={() => setRemoving("")}>Cancel</button>
                    </>
                  ) : (
                    <button type="button" className="iux-btn" data-variant="outline" onClick={() => setRemoving(host)}>Remove</button>
                  )}
                </span>
              ) : null}
            </li>
          ))}
        </ul>
      ) : <p className="text-(--iux-muted-foreground)">No host is listed.</p>}
      {scope.editable ? (
        <form className="space-y-2" onSubmit={(event) => {
          event.preventDefault();
          void change(() => api.websecAddScopeHosts(wanted, statement), () => { setHostsText(""); setStatement(""); });
        }}>
          <label className="flex min-w-0 flex-col gap-1">
            <span>Hosts to add</span>
            <textarea className="iux-input min-h-16 font-mono" dir="ltr" value={hostsText} onChange={(event) => setHostsText(event.target.value)} />
          </label>
          <label className="flex min-w-0 flex-col gap-1">
            <span>Who authorized testing these hosts?</span>
            <input className="iux-input" value={statement} onChange={(event) => setStatement(event.target.value)} />
          </label>
          <p className="text-xs text-(--iux-muted-foreground)">Add only hosts you own or have written permission to test.</p>
          <button type="submit" className="iux-btn" data-variant="primary"
            disabled={busy || !wanted.length || statement.trim().length < 10}>
            Add to the scope
          </button>
        </form>
      ) : null}
      {failure ? <p role="alert" className="text-(--iux-danger)" translate="no">{failure}</p> : null}
    </div>
  );
}
