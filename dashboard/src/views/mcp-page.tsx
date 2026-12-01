/**
 * Help → MCP servers: attach snippets for major hosts, tool groups with safety
 * and verification slots (engine / widgets / apps), plus planned lab gaps.
 */
import { useEffect, useState } from "react";
import { PlugsIcon } from "@phosphor-icons/react";
import { AppShell } from "../shell/app-shell";
import { TopBar } from "../shell/top-bar";
import { Badge, CopyButton, PageHead, Section, Status } from "../components/ui";
import { Action, HelpButton, Snippet } from "./mcp-ui";
import { hostStore } from "../lib/api";
import { McpPluginCards } from "./mcp-plugin-cards";
import { McpCodexPluginCards } from "./mcp-codex-plugin-cards";
import { McpHostPluginCards } from "./mcp-host-plugin-cards";
import {
  MCP_GROUPS,
  MCP_PLAN,
  MCP_PLANNED_SECTIONS,
  MCP_PLUGINS,
  MCP_SERVER_FILE,
  MCP_SKILLS,
  MCP_VERIFICATION,
  antigravitySnippet,
  claudeCodeSnippet,
  claudeDesktopSnippet,
  claudePluginSnippet,
  codexSnippet,
  cursorSnippet,
  genericSnippet,
  codexPluginSnippet,
  hostPluginSnippet,
  openCodeSnippet,
  serverName,
  zcodeSnippet,
  type ToolSafety,
  type VerifySlot,
  type VerifyStatus
} from "../lib/mcp-guides";

const SAFETY_LABEL: Record<ToolSafety, string> = {
  "read-only": "read-only",
  armed: "armed",
  confirm: "confirm",
  panic: "panic stop",
  "windows-only": "Windows only",
  write: "write"
};

const SAFETY_TONE: Record<ToolSafety, "success" | "warning" | "danger" | undefined> = {
  "read-only": "success",
  armed: "warning",
  confirm: "danger",
  panic: undefined,
  "windows-only": undefined,
  write: "warning"
};

const VERIFY_TONE: Record<VerifyStatus, "success" | "warning" | "danger" | undefined> = {
  none: undefined,
  pending: "warning",
  verified: "success",
  "n/a": undefined
};

/** One verification slot as a badge; the proof is in the tooltip and the group's dialog. */
function VerifyBadges({ label, slot }: { label: string; slot: VerifySlot }) {
  return (
    <span className="inline-flex items-center gap-1 text-xs" title={slot.proof ?? undefined}>
      <span className="text-(--iux-muted-foreground)">{label}</span>
      <Badge tone={VERIFY_TONE[slot.status]}>{slot.status}</Badge>
    </span>
  );
}

/** A collapsed card that opens itself when the address points at it. */
function Fold({ id, title, meta, help, children }: { id: string; title: string; meta?: React.ReactNode; help?: React.ReactNode; children: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const follow = () => { if (window.location.hash === `#${id}`) setOpen(true); };
    follow();
    window.addEventListener("hashchange", follow);
    return () => window.removeEventListener("hashchange", follow);
  }, [id]);
  return (
    <section id={id} className="rounded-lg border border-(--iux-border) bg-(--iux-card)">
      <div className="flex items-center gap-2 pe-2">
        <button type="button" aria-expanded={open} onClick={() => setOpen((value) => !value)}
          className="iux-touch-target flex min-w-0 flex-1 flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2.5 text-start">
          <span aria-hidden className={`text-(--iux-muted-foreground) transition-transform ${open ? "rotate-90" : ""}`}>›</span>
          <h2 className="text-sm font-medium">{title}</h2>
          {meta}
        </button>
        {help}
      </div>
      {open ? <div className="border-t border-(--iux-border)">{children}</div> : null}
    </section>
  );
}

export default function McpPage() {
  const { data, error } = hostStore.use();
  const root = data?.host?.root;
  const python = data?.host?.pythonExecutable;
  const os = data?.host?.os;
  const toolCount = MCP_GROUPS.reduce((n, g) => n + g.tools.length, 0);
  const [checkSignal, setCheckSignal] = useState(0);
  const clients = [
    { label: "Claude Code", text: claudeCodeSnippet(root, os, python) },
    { label: "Claude Desktop", text: claudeDesktopSnippet(root, os, python) },
    { label: "Codex", text: codexSnippet(root, python) },
    { label: "Cursor", text: cursorSnippet(root, python) },
    { label: "OpenCode", text: openCodeSnippet(root, python) },
    { label: "Zcode", text: zcodeSnippet(root, python) },
    { label: "Antigravity", text: antigravitySnippet(root, python) },
    { label: "Generic stdio", text: genericSnippet() }
  ];
  const terminalSetup = [claudePluginSnippet(root, python), codexPluginSnippet(root, python),
    ...(["cursor", "zcode", "grok"] as const).map((host) => hostPluginSnippet(host, root, python))].join("\n");

  return (
    <AppShell activeId="mcp">
      <TopBar title="MCP servers" icon={<PlugsIcon size={20} weight="duotone" />} />
      <main className="mx-auto flex w-full max-w-5xl flex-col gap-6 p-4 sm:p-6">
        <PageHead
          icon={<PlugsIcon size={22} />}
          title="MCP servers"
          description="One stdio server on this computer. The model decides; the console guards every step."
        />

        <Section id="mcp-plugins" title="Agent plugins" description="Server and lab skills for each agent app. Every change is previewed first."
          action={<div className="flex flex-wrap items-center gap-1.5">
            <Action label="Check all" onClick={() => setCheckSignal((value) => value + 1)} />
            <CopyButton text={terminalSetup} label="Copy terminal setup" />
          </div>}>
          <div className="divide-y divide-(--iux-border) rounded-md border border-(--iux-border)">
            <McpPluginCards root={root} python={python} os={os} checkSignal={checkSignal} />
            <McpCodexPluginCards root={root} python={python} checkSignal={checkSignal} />
            <McpHostPluginCards root={root} python={python} checkSignal={checkSignal} />
          </div>
        </Section>

        <Section id="mcp-setup" title="Connect a client" description="Copy a config, or open its guide."
          action={<HelpButton name="What this server is" description="Standard library only. Start it from the repo.">
            <p className="text-sm leading-relaxed"><code translate="no">{serverName(os)}</code> (<code translate="no">{MCP_SERVER_FILE}</code>)</p>
            <p className="text-sm leading-relaxed"><span data-no-translate className="tabular-nums">{toolCount}</span> <span>tools, plus prompts and Cleanup Lab UI resources.</span></p>
            {root ? <p className="text-sm text-(--iux-muted-foreground)">Repo path: <code translate="no">{root}</code></p>
              : <p className="text-sm text-(--iux-muted-foreground)">Connect the local console to fill this computer's repo path. Until then the snippets use {"<repo>"}.</p>}
            <p className="text-sm text-(--iux-muted-foreground)">
              Coverage plan: <code translate="no">{MCP_PLAN}</code> · verification registry: <code translate="no">{MCP_VERIFICATION}</code> ·
              skills: <code translate="no">{MCP_SKILLS}</code> · plugins: <code translate="no">{MCP_PLUGINS}</code>
            </p>
          </HelpButton>}>
          {error && <Status value={{ ok: false, text: error }} />}
          <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
            {clients.map((client) => (
              <li key={client.label} data-client={client.label} className="flex items-center gap-1 rounded-md border border-(--iux-border) py-1 ps-3 pe-1">
                <span className="min-w-0 flex-1 truncate text-sm">{client.label}</span>
                <CopyButton text={client.text} label={`Copy ${client.label}`} />
                <HelpButton name={client.label}><Snippet label={client.label} text={client.text} /></HelpButton>
              </li>
            ))}
          </ul>
        </Section>

        {MCP_GROUPS.map((group) => (
          <Fold
            key={group.id}
            id={`mcp-${group.id}`}
            title={group.title}
            meta={<>
              <span data-no-translate className="text-xs text-(--iux-muted-foreground)">{group.tools.length} tools</span>
              <VerifyBadges label="engine" slot={group.engineUsage} />
              <VerifyBadges label="widgets" slot={group.widgets} />
              <VerifyBadges label="apps" slot={group.apps} />
            </>}
            help={<HelpButton name={group.title} description={`${group.platform} · ${group.docs}`}>
              <ul className="list-disc ps-5 text-sm leading-relaxed">
                {group.rules.map((rule) => <li key={rule}>{rule}</li>)}
              </ul>
              <ul className="space-y-1 text-xs text-(--iux-muted-foreground)">
                {([["engine", group.engineUsage], ["widgets", group.widgets], ["apps", group.apps]] as const).map(([kind, slot]) =>
                  <li key={kind}>{kind}: <span translate="no">{slot.proof ?? "—"}</span></li>)}
              </ul>
            </HelpButton>}
          >
            <ul className="divide-y divide-(--iux-border)">
              {group.tools.map((tool) => (
                <li key={tool.name} className="flex flex-wrap items-center gap-x-2 gap-y-1 px-3 py-1.5 text-sm">
                  <code translate="no" className="font-medium">{tool.name}</code>
                  <Badge tone={SAFETY_TONE[tool.safety]}>{SAFETY_LABEL[tool.safety]}</Badge>
                  <span className="min-w-0 flex-1 basis-48 text-xs text-(--iux-muted-foreground)">{tool.summary}</span>
                  {([["engine", tool.engineUsage], ["widget", tool.widget], ["app", tool.app]] as const).map(([kind, slot]) =>
                    slot && slot.status !== "none" ? <VerifyBadges key={kind} label={kind} slot={slot} /> : null)}
                </li>
              ))}
            </ul>
          </Fold>
        ))}

        <Fold id="mcp-planned" title="Planned lab coverage">
          <ul className="divide-y divide-(--iux-border)">
            {MCP_PLANNED_SECTIONS.map((section) => (
              <li key={section.id} className="flex flex-col gap-1 px-3 py-2 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <code translate="no" className="font-medium">{section.id}</code>
                  <span className="font-medium">{section.title}</span>
                </div>
                <p className="text-(--iux-muted-foreground)">{section.note}</p>
                <div className="flex flex-wrap gap-3">
                  <VerifyBadges label="engine" slot={section.engineUsage} />
                  <VerifyBadges label="widgets" slot={section.widgets} />
                  <VerifyBadges label="apps" slot={section.apps} />
                </div>
              </li>
            ))}
          </ul>
        </Fold>

        <Section id="mcp-troubleshoot" title="Troubleshooting" description="Permissions, armed mode and the Web Sec scope file.">
          <ul className="list-disc ps-5 text-sm leading-relaxed">
            <li>macOS screenshots need Screen Recording; the accessibility tree needs Accessibility. Grant them from the macOS Lab dashboard, not from the agent.</li>
            <li>Input tools refuse while control mode is off. Arm it from the dashboard. It expires by itself.</li>
            <li>Web Sec scans outside the declared scope file are refused. Edit the scope on the Web Sec Lab page.</li>
            <li>Windows Apps tools appear only on Windows. An empty allowlist means the agent sees no apps.</li>
            <li>To contribute a verification, set <code translate="no">status</code> to <code translate="no">verified</code> and fill <code translate="no">proof</code> in <code translate="no">{MCP_VERIFICATION}</code>.</li>
            <li>Start the server with <code translate="no">{`python3 ${MCP_SERVER_FILE}`}</code> from the repo, or <code translate="no">{genericSnippet()}</code>.</li>
          </ul>
        </Section>
      </main>
    </AppShell>
  );
}
