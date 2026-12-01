/**
 * Check and install os-lab Cursor / ZCode / Grok Build plugins. Preview here;
 * install, update and uninstall run only from a terminal.
 */
import { useCallback, useEffect, useState } from "react";
import { Modal, Skeleton, Status } from "../components/ui";
import { api, type HostPluginHost, type HostPluginPlan, type HostPluginState, type HostPluginUpdates } from "../lib/api";
import { cursorSnippet, hostPluginSnippet, scriptCommand, zcodeSnippet } from "../lib/mcp-guides";
import { Action, ClientRow, HelpButton, Snippet, State, Terminal, message, useCheckSignal } from "./mcp-ui";

type Note = { ok: boolean; text: string } | null;

const HOSTS: { id: HostPluginHost; title: string; description: string }[] = [
  { id: "cursor", title: "Cursor", description: "Project .cursor/mcp.json plus the Cursor plugin package." },
  { id: "zcode", title: "ZCode", description: "Project .zcode/mcp.json plus the ZCode plugin package." },
  { id: "grok", title: "Grok Build", description: "Marketplace entry and project .grok/mcp.json." },
];

function HostCard({ host, title, description, root, python, checkSignal }: { host: HostPluginHost; title: string; description: string; root?: string; python?: string | null; checkSignal: number }) {
  const [state, setState] = useState<HostPluginState | null>(null);
  const [updates, setUpdates] = useState<HostPluginUpdates | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<Note>(null);
  const [plan, setPlan] = useState<HostPluginPlan | null>(null);

  const refresh = useCallback(async () => {
    try {
      const next = await api.hostPlugin(host);
      if (!next.install) throw new Error(`The console did not report the ${title} plugin state.`);
      setState(next);
      setLoadError(null);
    } catch (error) {
      setState(null);
      setLoadError(message(error));
    }
  }, [host, title]);
  useEffect(() => { void refresh(); }, [refresh]);

  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    setNote(null);
    try {
      await work();
    } catch (error) {
      setNote({ ok: false, text: message(error) });
    } finally {
      setBusy(false);
    }
  };
  const preview = (action: "install" | "update" | "uninstall") =>
    run(async () => setPlan(await api.hostPluginPreview(host, action)));
  const check = () =>
    run(async () => {
      setUpdates(await api.hostPluginCheck(host, true));
      await refresh();
    });

  useCheckSignal(checkSignal, () => { if (state) void check(); });

  const config = host === "cursor" ? cursorSnippet(root, python) : host === "zcode" ? zcodeSnippet(root, python) : null;
  const help = (command: string) => (
    <HelpButton name={title} description={description}>
      <Terminal command={command} />
      {config ? <Snippet label="MCP only, without the plugin" text={config} /> : null}
    </HelpButton>
  );
  if (loadError) {
    return (
      <div id={`mcp-${host}-cards`}>
        <ClientRow id={`mcp-card-${host}`} name={title} state={<State tone={undefined} label="Console offline" />}
          actions={<Action label="Try again" onClick={() => void refresh()} />} help={help(hostPluginSnippet(host, root, python))}>
          <p className="text-xs text-(--iux-muted-foreground)">{loadError}</p>
        </ClientRow>
      </div>
    );
  }
  if (!state) return <div id={`mcp-${host}-cards`} className="p-3"><Skeleton rows={1} /></div>;

  const { install, checkoutVersion, terminalCommand } = state;
  const duplicates = install.duplicates.map((row) => row.name);
  const command = terminalCommand ? scriptCommand(terminalCommand, root, python) : hostPluginSnippet(host, root, python);

  return (
    <div id={`mcp-${host}-cards`}>
      <ClientRow id={`mcp-card-${host}`} name={title} hint={description}
        state={<>
          {!install.installed
            ? <State tone={undefined} label="Not installed" />
            : <State tone="success" label="Installed" version={checkoutVersion} />}
          {!updates ? null
            : updates.published?.note ? <State tone="warning" label="Published version unavailable" />
              : updates.updatesAvailable.length ? <State tone="warning" label="Update available" version={updates.updatesAvailable.join(", ")} />
                : <State tone="success" label="Up to date" />}
        </>}
        actions={<>
          {!install.installed
            ? <Action primary label="Preview install" disabled={busy} onClick={() => void preview("install")} />
            : (
              <>
                <Action label="Preview update" disabled={busy} onClick={() => void preview("update")} />
                <Action label="Preview uninstall" disabled={busy} onClick={() => void preview("uninstall")} />
              </>
            )}
          <Action label="Check for updates" disabled={busy} onClick={() => void check()} />
        </>}
        help={help(command)}>
        {install.error ? <Status value={{ ok: false, text: install.error }} /> : null}
        {duplicates.length ? <p className="text-xs text-(--iux-muted-foreground)">Other MCP entries also run this server: <span translate="no">{duplicates.join(", ")}</span></p> : null}
        {state.doctor.checks.filter((row) => !row.ok).map((row) => <Status key={row.name} value={{ ok: false, text: row.fix ?? row.detail }} />)}
        <Status value={note} />
      </ClientRow>

      {plan ? (
        <Modal title="Review the change" description="Nothing has changed yet. Run the terminal command after you approve." onClose={() => setPlan(null)}>
          <div className="flex flex-col gap-3">
            {plan.commands.map((command) => <Terminal key={command} command={command} />)}
            <Terminal command={plan.terminalCommand ?? scriptCommand(`python3 scripts/${host}-plugin.py ${plan.action}`, root, python)} />
            {[...(plan.manual ?? []), ...(plan.warnings ?? [])].map((text) => <p key={text} className="text-sm text-(--iux-muted-foreground)">{text}</p>)}
            <div className="flex flex-wrap justify-end gap-2">
              <Action label="Close" onClick={() => setPlan(null)} />
            </div>
          </div>
        </Modal>
      ) : null}
    </div>
  );
}

export function McpHostPluginCards({ root, python, checkSignal = 0 }: { root?: string; python?: string | null; checkSignal?: number }) {
  return (
    <div id="mcp-host-plugin-cards" className="divide-y divide-(--iux-border)">
      {HOSTS.map((row) => (
        <HostCard key={row.id} host={row.id} title={row.title} description={row.description} root={root} python={python} checkSignal={checkSignal} />
      ))}
    </div>
  );
}
