/**
 * Check and install the os-lab Codex plugin. Changes are previewed here; install,
 * update and uninstall run only from a terminal (Codex has no agent apply path).
 */
import { useCallback, useEffect, useState } from "react";
import { Modal, Skeleton, Status } from "../components/ui";
import { api, type CodexPluginPlan, type CodexPluginState, type CodexPluginUpdates } from "../lib/api";
import { codexPluginSnippet, codexSnippet, scriptCommand } from "../lib/mcp-guides";
import { Action, ClientRow, HelpButton, Snippet, State, Terminal, message, useCheckSignal } from "./mcp-ui";

type Note = { ok: boolean; text: string } | null;

export function McpCodexPluginCards({ root, python, checkSignal = 0 }: { root?: string; python?: string | null; checkSignal?: number }) {
  const [state, setState] = useState<CodexPluginState | null>(null);
  const [updates, setUpdates] = useState<CodexPluginUpdates | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<Note>(null);
  const [plan, setPlan] = useState<CodexPluginPlan | null>(null);

  const refresh = useCallback(async () => {
    try {
      const next = await api.codexPlugin();
      if (!next.codex) throw new Error("The console did not report the Codex plugin state.");
      setState(next);
      setLoadError(null);
    } catch (error) {
      setState(null);
      setLoadError(message(error));
    }
  }, []);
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
    run(async () => setPlan(await api.codexPluginPreview(action)));
  const check = () =>
    run(async () => {
      setUpdates(await api.codexPluginCheck(true));
      await refresh();
    });

  useCheckSignal(checkSignal, () => { if (state) void check(); });

  const help = (command: string) => (
    <HelpButton name="Codex" description="Codex installs run in a terminal.">
      <Terminal command={command} />
      <Snippet label="MCP only, without the plugin" text={codexSnippet(root, python)} />
    </HelpButton>
  );
  if (loadError) {
    return (
      <div id="mcp-codex-cards">
        <ClientRow id="mcp-card-codex" name="Codex" state={<State tone={undefined} label="Console offline" />}
          actions={<Action label="Try again" onClick={() => void refresh()} />} help={help(codexPluginSnippet(root, python))}>
          <p className="text-xs text-(--iux-muted-foreground)">{loadError}</p>
        </ClientRow>
      </div>
    );
  }
  if (!state) return <div id="mcp-codex-cards" className="p-3"><Skeleton rows={1} /></div>;

  const { codex, checkoutVersion, terminalCommand } = state;
  const outdated = !!codex.installed && !!codex.version && codex.version !== checkoutVersion;
  const duplicates = codex.duplicates.map((row) => row.name);
  const command = terminalCommand ? scriptCommand(terminalCommand, root, python) : codexPluginSnippet(root, python);

  return (
    <div id="mcp-codex-cards">
      <ClientRow id="mcp-card-codex" name="Codex" hint="Server and lab skills for the Codex CLI and desktop app."
        state={<>
          {!codex.cli ? <State tone="danger" label="Codex CLI not found" />
            : !codex.installed ? <State tone={undefined} label="Not installed" />
              : codex.enabled === false ? <State tone="warning" label="Disabled" version={codex.version} />
                : outdated ? <State tone="warning" label="Update available" version={`${codex.version} → ${checkoutVersion}`} />
                  : <State tone="success" label="Installed" version={codex.version} />}
          {!updates ? null
            : updates.published?.note ? <State tone="warning" label="Published version unavailable" />
              : updates.updatesAvailable.length ? <State tone="warning" label="Update available" version={updates.updatesAvailable.join(", ")} />
                : <State tone="success" label="Up to date" />}
        </>}
        actions={<>
          {!codex.installed
            ? <Action primary label="Preview install" disabled={busy || !codex.cli} onClick={() => void preview("install")} />
            : (
              <>
                <Action primary={outdated} label="Preview update" disabled={busy} onClick={() => void preview("update")} />
                <Action label="Preview uninstall" disabled={busy} onClick={() => void preview("uninstall")} />
              </>
            )}
          <Action label="Check for updates" disabled={busy} onClick={() => void check()} />
        </>}
        help={help(command)}>
        {codex.error ? <Status value={{ ok: false, text: codex.error }} /> : null}
        {duplicates.length ? <p className="text-xs text-(--iux-muted-foreground)">Other MCP entries also run this server: <span translate="no">{duplicates.join(", ")}</span></p> : null}
        {state.doctor.checks.filter((row) => !row.ok).map((row) => <Status key={row.name} value={{ ok: false, text: row.fix ?? row.detail }} />)}
        <Status value={note} />
      </ClientRow>

      {plan ? (
        <Modal title="Review the change" description="Nothing has changed yet. Run the terminal command after you approve." onClose={() => setPlan(null)}>

          <div className="flex flex-col gap-3">
            {plan.commands.map((command) => <Terminal key={command} command={command} />)}
            <Terminal command={plan.terminalCommand ?? scriptCommand(`python3 scripts/codex-plugin.py ${plan.action}`, root, python)} />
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
