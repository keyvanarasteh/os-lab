/**
 * Check, install and update the os-lab Claude plugin (Claude Code) and extension (Claude
 * Desktop). Every change is previewed first and runs only after Confirm. Without the local
 * console the cards show the terminal commands instead.
 */
import { useCallback, useEffect, useState } from "react";
import { Modal, Skeleton, Status } from "../components/ui";
import { api, type ClaudePluginAction, type ClaudePluginPlan, type ClaudePluginState, type ClaudePluginUpdates } from "../lib/api";
import { claudeCodeSnippet, claudeDesktopSnippet, claudePluginSnippet } from "../lib/mcp-guides";
import { Action, ClientRow, HelpButton, Snippet, State, Terminal, message, useCheckSignal } from "./mcp-ui";

type Note = { ok: boolean; text: string } | null;

export function McpPluginCards({ root, python, os, checkSignal = 0 }: { root?: string; python?: string | null; os?: string; checkSignal?: number }) {
  const [state, setState] = useState<ClaudePluginState | null>(null);
  const [updates, setUpdates] = useState<ClaudePluginUpdates | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<Note>(null);
  const [plan, setPlan] = useState<ClaudePluginPlan | null>(null);

  const refresh = useCallback(async () => {
    try {
      const next = await api.claudePlugin();
      if (!next.code || !next.desktop) throw new Error("The console did not report the plugin state.");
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
  const preview = (action: ClaudePluginAction, updateCheck?: boolean) =>
    run(async () => setPlan(await api.claudePluginPreview(action, updateCheck)));
  const check = () =>
    run(async () => {
      const next = await api.claudePluginCheck(true);
      setUpdates(next);
      await refresh();
    });
  useCheckSignal(checkSignal, () => { if (state) void check(); });
  const confirm = (token: string) =>
    run(async () => {
      setPlan(null);
      const result = await api.claudePluginApply(token);
      const failed = result.steps.find((step) => !step.ok);
      setNote({ ok: result.ok, text: failed ? failed.message : result.next });
      await refresh();
    });

  const help = (
    <HelpButton name="Claude Code" description="Install from this page, or run the command in a terminal.">
      <Terminal command={claudePluginSnippet(root, python)} />
      <Snippet label="MCP only, without the plugin" text={claudeCodeSnippet(root, os, python)} />
    </HelpButton>
  );
  if (loadError) {
    return (
      <div id="mcp-claude-plugin">
        <ClientRow id="mcp-card-code" name="Claude Code" state={<State tone={undefined} label="Console offline" />}
          actions={<Action label="Try again" onClick={() => void refresh()} />} help={help}>
          <p className="text-xs text-(--iux-muted-foreground)">{loadError}</p>
        </ClientRow>
      </div>
    );
  }
  if (!state) return <div id="mcp-claude-plugin" className="p-3"><Skeleton rows={2} /></div>;

  const { code, desktop, checkoutVersion } = state;
  const install = code.installed.find((row) => row.scope === "user") ?? code.installed[0];
  const outdated = !!install && install.version !== checkoutVersion;
  const extension = desktop.extension;
  const duplicates = [...code.duplicates.map((row) => row.name), ...extension.duplicates];

  return (
    <div id="mcp-claude-plugin" className="divide-y divide-(--iux-border)">
      <ClientRow id="mcp-card-code" name="Claude Code" hint="Server, lab skills and a session check."
        state={!code.cli ? <State tone="danger" label="Claude Code not found" />
          : !install ? <State tone={undefined} label="Not installed" />
            : !install.enabled ? <State tone="warning" label="Disabled" version={install.version} />
              : outdated ? <State tone="warning" label="Update available" version={`${install.version} → ${checkoutVersion}`} />
                : <State tone="success" label="Installed" version={install.version} />}
        actions={!install ? <Action primary label="Install plugin" disabled={busy || !code.cli} onClick={() => void preview("install")} />
          : (
            <>
              <Action primary={outdated} label="Update plugin" disabled={busy} onClick={() => void preview("update")} />
              <Action label={install.enabled ? "Disable" : "Enable"} disabled={busy} onClick={() => void preview(install.enabled ? "disable" : "enable")} />
            </>
          )}
        help={help}>
        {code.error ? <Status value={{ ok: false, text: code.error }} /> : null}
      </ClientRow>

      <ClientRow id="mcp-card-desktop" name="Claude Desktop" hint="Claude Desktop asks you to confirm the install."
        state={desktop.app.installed === false ? <State tone="danger" label="Claude Desktop not found" />
          : !extension.installed ? <State tone={undefined} label="Not installed" />
            : extension.updateAvailable ? <State tone="warning" label="Update available" version={`${extension.version} → ${checkoutVersion}`} />
              : <State tone="success" label="Installed" version={extension.version} />}
        actions={<Action primary={!extension.installed || extension.updateAvailable} label={extension.installed ? "Update extension" : "Install extension"} disabled={busy || desktop.app.installed === false} onClick={() => void preview("extension-install")} />}
        help={<HelpButton name="Claude Desktop" description="Claude Desktop asks you to confirm the install.">
          <Snippet label="Claude Desktop" text={claudeDesktopSnippet(root, os, python)} />
        </HelpButton>} />

      <ClientRow id="mcp-card-updates" name="Claude updates"
        state={!updates ? <State tone={undefined} label="Not checked" version={checkoutVersion} />
          : updates.published?.note ? <State tone="warning" label="Published version unavailable" />
            : updates.updatesAvailable.length ? <State tone="warning" label="Update available" version={updates.updatesAvailable.join(", ")} />
              : <State tone="success" label="Up to date" version={checkoutVersion} />}
        actions={<>
          <Action label="Check for updates" disabled={busy} onClick={() => void check()} />
          <Action label="Turn on daily check" disabled={busy || !install} onClick={() => void preview("configure", true)} />
          <Action label="Turn off daily check" disabled={busy || !install} onClick={() => void preview("configure", false)} />
        </>}
        help={<HelpButton name="Claude updates" description="Checking asks GitHub for the published version.">
          <Terminal command={claudePluginSnippet(root, python).replace(/install$/, "updates --online")} />
        </HelpButton>}>
        {duplicates.length ? <p className="text-xs text-(--iux-muted-foreground)">Other MCP entries also run this server: <span translate="no">{duplicates.join(", ")}</span></p> : null}
        {state.doctor.checks.filter((row) => !row.ok).map((row) => <Status key={row.name} value={{ ok: false, text: row.fix ?? row.detail }} />)}
        <Status value={note} />
      </ClientRow>

      {plan ? (
        <Modal title="Review the change" description="Nothing has changed yet." onClose={() => setPlan(null)}>
          <div className="flex flex-col gap-3">
            {plan.commands.map((command) => <Terminal key={command} command={command} />)}
            {[...plan.manual, ...plan.warnings].map((text) => <p key={text} className="text-sm text-(--iux-muted-foreground)">{text}</p>)}
            <div className="flex flex-wrap justify-end gap-2">
              <Action label="Cancel" onClick={() => setPlan(null)} />
              <Action primary label="Confirm and run" disabled={busy || !plan.commands.length} onClick={() => void confirm(plan.token)} />
            </div>
          </div>
        </Modal>
      ) : null}
    </div>
  );
}
