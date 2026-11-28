/**
 * Notifications (WSD-12…15): channels, routing, quiet hours, digest and the inbox.
 *
 * The config view never carries a secret: the engine reports whether one is
 * configured and reads it from the keychain or an env-referenced file at send
 * time. "Send test" proves a channel before an incident does, and the inbox is the
 * in-app copy that never leaves this computer.
 */
import { useEffect, useState } from "react";

type Dict = Record<string, unknown>;
const asDict = (value: unknown): Dict => (value && typeof value === "object" ? value as Dict : {});
const asList = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);
const text = (value: unknown) => (typeof value === "string" ? value : typeof value === "number" ? String(value) : "");
const errorText = (error: unknown) => (error instanceof Error ? error.message : String(error));

type InboxItem = {
  id: string; at: number; kind: string; severity: string; target: string; message: string;
  status: string; state?: string; snoozedUntil?: number; escalations?: number;
};
export type NotifyView = {
  config: Dict; configError?: string; notifier?: { available: boolean; reason: string };
  inbox?: { items: InboxItem[]; counts: Record<string, number>; configError?: string };
};

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, { cache: "no-store", ...init });
  const data = (await res.json().catch(() => ({}))) as T & { error?: string };
  if (!res.ok) throw new Error(data.error || `${res.status} ${res.statusText}`);
  return data;
}
const post = <T,>(body: unknown) => call<T>("/api/websec/notifications", {
  method: "POST",
  headers: { "Content-Type": "application/json", "X-OSLab": "1" },
  body: JSON.stringify(body)
});

const when = (seconds?: number) => (seconds ? new Date(seconds * 1000).toLocaleString() : "");
const CHANNELS = ["desktop", "inbox", "email", "webhook"] as const;
const MINIMUMS = ["critical", "high", "medium", "low"] as const;

function ChannelToggle({ name, label, enabled, onToggle }: {
  name: string; label: string; enabled: boolean; onToggle: (value: boolean) => void;
}) {
  return (
    <label className="flex items-center gap-2">
      <input type="checkbox" checked={enabled} onChange={(event) => onToggle(event.target.checked)}
        aria-label={label} />
      <span className="font-medium">{label}</span>
    </label>
  );
}

export function NotificationsPanel({ reloadKey, onChanged }: { reloadKey?: number; onChanged?: () => void }) {
  const [view, setView] = useState<NotifyView | null>(null);
  const [error, setError] = useState("");
  const [draft, setDraft] = useState<Dict | null>(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);

  const load = () => {
    call<NotifyView>("/api/websec/notifications?status=open")
      .then((value) => {
        setView(value);
        setDraft(value.config);
        setError("");
      })
      .catch((reason) => setError(errorText(reason)));
  };
  useEffect(load, [reloadKey]);

  if (error && !view) return <p role="alert" className="text-sm text-(--iux-danger)"><span>Notifications are unavailable.</span> {error}</p>;
  if (!view || !draft) return <p role="status" className="text-sm text-(--iux-muted-foreground)">Loading notifications…</p>;

  const channels = asDict(draft.channels);
  const channel = (name: string) => asDict(channels[name]);
  const route = asDict(draft.route);
  const quiet = asDict(draft.quietHours);
  const digest = asDict(draft.digest);
  const routeChannels = asList(route.channels).map((value) => String(value));

  const updateChannel = (name: string, key: string, value: unknown) => {
    const next = { ...channels };
    next[name] = { ...channel(name), [key]: value };
    setDraft({ ...draft, channels: next });
  };
  const setRouteChannels = (name: string, on: boolean) => {
    const next = on ? [...routeChannels, name] : routeChannels.filter((value) => value !== name);
    setDraft({ ...draft, route: { ...route, channels: next } });
  };

  const save = async () => {
    setBusy(true);
    setResult(null);
    try {
      const saved = await post<NotifyView>({ action: "config", config: draft });
      setView(saved);
      setDraft(saved.config);
      setResult({ ok: true, text: "Notification settings saved on this computer." });
      onChanged?.();
    } catch (reason) {
      setResult({ ok: false, text: errorText(reason) });
    } finally {
      setBusy(false);
    }
  };

  const test = async (name: string) => {
    setBusy(true);
    setResult(null);
    try {
      const sent = await post<{ channel: string; status: string; reason?: string }>({ action: "test", channel: name });
      setResult({ ok: sent.status === "sent", text: sent.status === "sent"
        ? `The ${name} test was sent.`
        : `The ${name} test failed: ${sent.reason || sent.status}` });
    } catch (reason) {
      setResult({ ok: false, text: errorText(reason) });
    } finally {
      setBusy(false);
    }
  };

  const email = channel("email");
  const webhook = channel("webhook");
  return (
    <div className="space-y-4 text-sm">
      {view.configError ? <p role="alert" className="text-xs text-(--iux-warning)">{view.configError}</p> : null}
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={draft.enabled !== false}
          onChange={(event) => setDraft({ ...draft, enabled: event.target.checked })} />
        <span className="font-medium">Send notifications</span>
      </label>
      {view.notifier && !view.notifier.available ? (
        <p className="text-xs text-(--iux-muted-foreground)">This system has no desktop notifier; alerts stay in the inbox.</p>
      ) : null}

      <div className="grid gap-3 sm:grid-cols-2">
        <div className="space-y-1">
          <ChannelToggle name="desktop" label="Desktop" enabled={channel("desktop").enabled !== false}
            onToggle={(value) => updateChannel("desktop", "enabled", value)} />
          <div className="flex items-center gap-2">
            <button type="button" className="iux-btn" data-variant="outline" disabled={busy} onClick={() => void test("desktop")}>Send test</button>
          </div>
        </div>
        <div className="space-y-1">
          <p className="font-medium">In-app inbox</p>
          <p className="text-xs text-(--iux-muted-foreground)">Every alert is kept here, whether or not it leaves this computer.</p>
        </div>

        <fieldset className="space-y-2 rounded border border-(--iux-border) p-2">
          <ChannelToggle name="email" label="E-mail (SMTP with STARTTLS)" enabled={email.enabled === true}
            onToggle={(value) => updateChannel("email", "enabled", value)} />
          <label className="flex flex-col gap-1 text-xs">
            <span className="text-(--iux-muted-foreground)">Recipient</span>
            <input className="iux-input" dir="ltr" value={text(email.to)}
              onChange={(event) => updateChannel("email", "to", event.target.value)} />
          </label>
          <div className="grid grid-cols-3 gap-2 text-xs">
            <label className="col-span-2 flex min-w-0 flex-col gap-1">
              <span className="text-(--iux-muted-foreground)">SMTP host</span>
              <input className="iux-input" dir="ltr" value={text(email.host)}
                onChange={(event) => updateChannel("email", "host", event.target.value)} />
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-(--iux-muted-foreground)">Port</span>
              <input className="iux-input" type="number" min={1} max={65535} value={text(email.port) || "587"}
                onChange={(event) => updateChannel("email", "port", Number(event.target.value) || 587)} />
            </label>
          </div>
          <label className="flex flex-col gap-1 text-xs">
            <span className="text-(--iux-muted-foreground)">Username (optional)</span>
            <input className="iux-input" dir="ltr" value={text(email["username"])}
              onChange={(event) => updateChannel("email", "username", event.target.value)} />
          </label>
          <p className="text-xs text-(--iux-muted-foreground)">
            The password comes from the OS keychain or an env-referenced file; it is never stored here.
            {email.secretConfigured ? " A password is configured." : " No password is configured yet."}
          </p>
          <p className="text-xs text-(--iux-muted-foreground)">The connection always uses STARTTLS.</p>
          <button type="button" className="iux-btn" data-variant="outline" disabled={busy} onClick={() => void test("email")}>Send test</button>
        </fieldset>

        <fieldset className="space-y-2 rounded border border-(--iux-border) p-2">
          <ChannelToggle name="webhook" label="Webhook" enabled={webhook.enabled === true}
            onToggle={(value) => updateChannel("webhook", "enabled", value)} />
          <label className="flex flex-col gap-1 text-xs">
            <span className="text-(--iux-muted-foreground)">Format</span>
            <select className="iux-input" value={text(webhook.format) || "slack"}
              onChange={(event) => updateChannel("webhook", "format", event.target.value)}>
              <option value="slack">Slack</option>
              <option value="teams">Teams</option>
              <option value="json">Generic JSON</option>
            </select>
          </label>
          <p className="text-xs text-(--iux-muted-foreground)">
            The URL is a secret: it comes from the keychain or an env-referenced file.
            {webhook.secretConfigured ? " A URL is configured." : " No URL is configured yet."}
          </p>
          <button type="button" className="iux-btn" data-variant="outline" disabled={busy} onClick={() => void test("webhook")}>Send test</button>
        </fieldset>
      </div>

      <fieldset className="space-y-2">
        <legend className="text-xs font-semibold">Routing</legend>
        <div className="flex flex-wrap gap-3 text-xs">
          {CHANNELS.map((name) => (
            <label key={name} className="flex items-center gap-1">
              <input type="checkbox" checked={routeChannels.includes(name)}
                onChange={(event) => setRouteChannels(name, event.target.checked)} />
              <span>{name}</span>
            </label>
          ))}
        </div>
        <label className="flex items-center gap-2 text-xs">
          <span className="text-(--iux-muted-foreground)">Lowest severity sent</span>
          <select className="iux-input" value={text(route.minimum) || "high"}
            onChange={(event) => setDraft({ ...draft, route: { ...route, minimum: event.target.value } })}>
            {MINIMUMS.map((value) => <option key={value} value={value}>{value}</option>)}
          </select>
        </label>
        <p className="text-xs text-(--iux-muted-foreground)">
          One route for every domain. A per-domain route can be set from the CLI (`notify config --save`).
        </p>
      </fieldset>

      <div className="grid gap-3 sm:grid-cols-2">
        <fieldset className="space-y-1">
          <legend className="text-xs font-semibold">Quiet hours (local time)</legend>
          <div className="flex items-center gap-2 text-xs">
            <label className="flex items-center gap-1">
              <span className="text-(--iux-muted-foreground)">From</span>
              <input type="time" className="iux-input" value={text(quiet["from"])}
                onChange={(event) => setDraft({ ...draft, quietHours: { ...quiet, ["from"]: event.target.value } })} />
            </label>
            <label className="flex items-center gap-1">
              <span className="text-(--iux-muted-foreground)">To</span>
              <input type="time" className="iux-input" value={text(quiet.to)}
                onChange={(event) => setDraft({ ...draft, quietHours: { ...quiet, to: event.target.value } })} />
            </label>
          </div>
          <p className="text-xs text-(--iux-muted-foreground)">Critical findings are never held back.</p>
        </fieldset>
        <fieldset className="space-y-1">
          <legend className="text-xs font-semibold">Digest</legend>
          <div className="flex items-center gap-2 text-xs">
            <select className="iux-input" value={text(digest.every) || "immediate"}
              onChange={(event) => setDraft({ ...draft, digest: { ...digest, every: event.target.value } })}>
              <option value="immediate">Immediate</option>
              <option value="daily">One message a day</option>
            </select>
            <label className="flex items-center gap-1">
              <span className="text-(--iux-muted-foreground)">at</span>
              <input type="number" min={0} max={23} className="iux-input w-16" value={text(digest.hour) || "8"}
                onChange={(event) => setDraft({ ...draft, digest: { ...digest, hour: Number(event.target.value) || 0 } })} />
            </label>
          </div>
        </fieldset>
      </div>

      <label className="flex flex-wrap items-center gap-2 text-xs">
        <span className="text-(--iux-muted-foreground)">Remind about open items after this many hours (0 turns reminders off)</span>
        <input type="number" min={0} max={168} className="iux-input w-20" value={text(draft.reminderHours) || "24"}
          onChange={(event) => setDraft({ ...draft, reminderHours: Number(event.target.value) || 0 })} />
      </label>

      <div className="flex flex-wrap items-center gap-2">
        <button type="button" className="iux-btn" data-variant="primary" disabled={busy} onClick={() => void save()}>
          Save notifications
        </button>
        {result ? <p role={result.ok ? "status" : "alert"} className={`text-xs ${result.ok ? "text-(--iux-muted-foreground)" : "text-(--iux-danger)"}`}>{result.text}</p> : null}
      </div>
    </div>
  );
}

export function InboxPanel({ reloadKey, changed, onInspect }: {
  reloadKey?: number; changed?: () => void; onInspect?: (host: string) => void;
}) {
  const [data, setData] = useState<NotifyView["inbox"] | null>(null);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState("open");
  const [chosen, setChosen] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);

  const load = () => {
    call<NotifyView>(`/api/websec/notifications?status=${encodeURIComponent(filter)}`)
      .then((value) => {
        setData(value.inbox ?? { items: [], counts: {} });
        setError("");
        setChosen([]);
      })
      .catch((reason) => setError(errorText(reason)));
  };
  useEffect(load, [filter, reloadKey]);

  const act = async (body: Dict, done: string) => {
    setBusy(true);
    setResult(null);
    try {
      await post<Dict>(body);
      setResult({ ok: true, text: done });
      changed?.();
      load();
    } catch (reason) {
      setResult({ ok: false, text: errorText(reason) });
    } finally {
      setBusy(false);
    }
  };

  if (error && !data) return <p role="alert" className="text-sm text-(--iux-danger)"><span>The inbox is unavailable.</span> {error}</p>;
  if (!data) return <p role="status" className="text-sm text-(--iux-muted-foreground)">Loading the inbox…</p>;
  const items = data.items ?? [];
  const counts = data.counts ?? {};

  return (
    <div className="space-y-3 text-sm">
      {data.configError ? <p role="alert" className="text-xs text-(--iux-warning)">{data.configError}</p> : null}
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <label className="flex items-center gap-1">
          <span className="text-(--iux-muted-foreground)">Show</span>
          <select className="iux-input" value={filter} onChange={(event) => setFilter(event.target.value)}>
            <option value="open">Open</option>
            <option value="acknowledged">Acknowledged</option>
            <option value="resolved">Resolved</option>
            <option value="all">All</option>
          </select>
        </label>
        <span className="text-(--iux-muted-foreground)">
          <span dir="ltr" className="tabular-nums">{counts.open ?? 0}</span> open ·{" "}
          <span dir="ltr" className="tabular-nums">{counts.snoozed ?? 0}</span> snoozed ·{" "}
          <span dir="ltr" className="tabular-nums">{counts.acknowledged ?? 0}</span> acknowledged
        </span>
        <button type="button" className="iux-btn" data-variant="outline" disabled={busy || chosen.length === 0}
          onClick={() => void act({ action: "ack", ids: chosen }, "Acknowledged.")}>
          Acknowledge selected
        </button>
        <button type="button" className="iux-btn" data-variant="outline" disabled={busy}
          onClick={() => void act({ action: "ack", all: true }, "Acknowledged every open item.")}>
          Acknowledge all
        </button>
      </div>

      {items.length ? (
        <ul className="divide-y divide-(--iux-border) text-xs">
          {items.map((item) => (
            <li key={item.id} className="flex flex-wrap items-start gap-2 py-2">
              <input type="checkbox" aria-label={`Select ${item.id}`} checked={chosen.includes(item.id)}
                onChange={(event) => setChosen(event.target.checked ? [...chosen, item.id] : chosen.filter((id) => id !== item.id))} />
              <span className={`w-16 shrink-0 font-semibold uppercase ${item.severity === "critical" ? "text-(--iux-danger)" : "text-(--iux-warning)"}`}>
                {item.severity}
              </span>
              <span className="min-w-0 flex-1">
                <span dir="ltr" className="font-medium" translate="no">{item.target || "scope"}</span>
                <span className="block text-(--iux-muted-foreground)" translate="no">{item.message}</span>
                <span className="block text-(--iux-muted-foreground)">
                  {when(item.at)} · {item.kind} · {item.state || item.status}
                  {item.escalations ? ` · escalated ${item.escalations}` : ""}
                </span>
              </span>
              <span className="flex flex-wrap gap-1">
                {item.target ? (
                  <button type="button" className="iux-btn" data-variant="ghost" onClick={() => onInspect?.(item.target)}>Open domain</button>
                ) : null}
                <button type="button" className="iux-btn" data-variant="ghost" disabled={busy}
                  onClick={() => void act({ action: "ack", ids: [item.id] }, "Acknowledged.")}>Acknowledge</button>
                <button type="button" className="iux-btn" data-variant="ghost" disabled={busy}
                  onClick={() => void act({ action: "snooze", id: item.id, days: 1 }, "Snoozed for one day.")}>Snooze 1d</button>
                <button type="button" className="iux-btn" data-variant="ghost" disabled={busy}
                  onClick={() => void act({ action: "snooze", id: item.id, days: 7 }, "Snoozed for seven days.")}>Snooze 7d</button>
                <button type="button" className="iux-btn" data-variant="ghost" disabled={busy}
                  onClick={() => void act({ action: "snooze", id: item.id, untilResolved: true }, "Snoozed until the check recovers.")}>
                  Until resolved
                </button>
                <button type="button" className="iux-btn" data-variant="ghost" disabled={busy}
                  onClick={() => void act({ action: "resolve", id: item.id }, "Resolved.")}>Resolve</button>
              </span>
            </li>
          ))}
        </ul>
      ) : <p className="text-(--iux-muted-foreground)">No notification matches this filter.</p>}
      {result ? <p role={result.ok ? "status" : "alert"} className={`text-xs ${result.ok ? "text-(--iux-muted-foreground)" : "text-(--iux-danger)"}`}>{result.text}</p> : null}
    </div>
  );
}
