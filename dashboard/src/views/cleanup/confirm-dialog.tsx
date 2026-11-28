import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { CaretRightIcon, CheckCircleIcon, PauseCircleIcon, TrashIcon, WarningIcon, XIcon } from "@phosphor-icons/react";
import { Empty, Status, keepModalFocus } from "../../components/ui";
import type { CleanupJob, CleanupPlan, CleanupResult, CleanupSelection } from "../../lib/api";
import { bytes, itemStatusLabel } from "./format";
import { ProtectedConfirm } from "./protected-confirm";

export const PathSource = ({ source }: { source?: string }) => <span className="text-(--iux-muted-foreground)">Source: <code translate="no">{source || "catalog"}</code></span>;

type PlanItem = CleanupPlan["items"][number];

/** Skipped items that share a name and a reason collapse into one row with a count. */
function groupSkipped(items: PlanItem[]) {
  const groups = new Map<string, { item: PlanItem; reason: string; count: number }>();
  for (const item of items) {
    const reason = item.reason || itemStatusLabel(item.status);
    const key = `${item.entryName}\u0000${reason}`;
    const group = groups.get(key);
    if (group) group.count += 1;
    else groups.set(key, { item, reason, count: 1 });
  }
  return [...groups.values()];
}

/** Rows a group shows before asking: one entry can expand to thousands of paths. */
const GROUP_PAGE = 100;

/** A row is worth listing when it takes space, or when removing it needs a deliberate look. */
const isListed = (item: PlanItem) => item.sizeBytes > 0 || !!item.protected || !!item.admin;

/** Stable across rebuilt plans, so an unticked path stays unticked. */
const itemKey = (item: PlanItem) => `${item.entryId}\u0000${item.path}`;

/** Listed ready items grouped by catalog entry, largest first. */
function groupReady(items: PlanItem[]) {
  const groups = new Map<string, { id: string; name: string; bytes: number; live: boolean; protected: boolean; admin: boolean; items: PlanItem[] }>();
  for (const item of items) {
    if (!isListed(item)) continue;
    let group = groups.get(item.entryId);
    if (!group) groups.set(item.entryId, group = { id: item.entryId, name: item.entryName, bytes: 0, live: false, protected: false, admin: false, items: [] });
    group.bytes += item.sizeBytes;
    group.live ||= !!item.liveContent;
    group.protected ||= !!item.protected;
    group.admin ||= !!item.admin;
    group.items.push(item);
  }
  for (const group of groups.values()) group.items.sort((a, b) => b.sizeBytes - a.sizeBytes);
  return [...groups.values()].sort((a, b) => b.bytes - a.bytes);
}

const CHECKBOX = "size-4 shrink-0 accent-[#f36c21]";

/** One entry's items, closed by default; rows are only rendered while it is open. */
function ReadyGroup({ group, largest, picked, onPick }: {
  group: ReturnType<typeof groupReady>[number]; largest: number;
  picked: (item: PlanItem) => boolean;
  /** Absent when nothing can be changed any more, or the plan carries no item ids. */
  onPick?: (items: PlanItem[], on: boolean) => void;
}) {
  const [open, setOpen] = useState(false);
  const [all, setAll] = useState(false);
  const shown = all ? group.items : group.items.slice(0, GROUP_PAGE);
  const on = group.items.filter(picked).length;
  return <li className="px-1 py-2.5 text-sm">
    <div className="flex items-start gap-2">
      <input type="checkbox" className={`${CHECKBOX} mt-0.5`} aria-label={`Include ${group.name}`} disabled={!onPick}
        checked={on === group.items.length} ref={(el) => { if (el) el.indeterminate = on > 0 && on < group.items.length; }}
        onChange={(event) => onPick?.(group.items, event.target.checked)} />
      <button type="button" className="block min-w-0 flex-1 cursor-pointer text-start" aria-expanded={open} onClick={() => setOpen((value) => !value)}>
        <span className="flex items-center gap-2">
          <CaretRightIcon size={12} aria-hidden="true" className={`shrink-0 ${open ? "rotate-90" : "rtl:rotate-180"}`} />
          <span className="min-w-0 flex-1 truncate font-medium">{group.name}</span>
          {group.protected && <span className="iux-badge shrink-0" data-tone="danger">High risk</span>}
          {group.admin && <span className="iux-badge shrink-0" data-tone="danger">Admin</span>}
          {group.items.length > 1 && <span dir="ltr" className="iux-badge shrink-0 tabular-nums" data-variant="secondary">×{group.items.length}</span>}
          <span dir="ltr" className="shrink-0 tabular-nums">{bytes(group.bytes)}</span>
        </span>
        <span aria-hidden="true" className="mt-1.5 block h-1 overflow-hidden rounded-full bg-(--iux-muted)">
          <span className="block h-full rounded-full bg-[#f36c21]" style={{ width: `${largest > 0 ? Math.max(2, Math.round((group.bytes / largest) * 100)) : 0}%` }} />
        </span>
      </button>
    </div>
    {open && <div className="mt-2 ps-6">
      {group.live && <p className="text-xs text-(--iux-muted-foreground)">Apps keep writing here. Whatever is inside when the clean runs is removed.</p>}
      <ul className="divide-y divide-(--iux-border)">
        {shown.map((item, index) => <li key={`${item.path}-${index}`} className="py-2">
          <label className="flex cursor-pointer items-start gap-2">
            <input type="checkbox" className={CHECKBOX} checked={picked(item)} disabled={!onPick}
              onChange={(event) => onPick?.([item], event.target.checked)} />
            <span className="min-w-0 flex-1">
              <span className="flex items-baseline gap-2">
                <span className="min-w-0 flex-1 break-all text-xs" translate="no" dir="ltr">{item.path}</span>
                {item.sizeUnknown && !item.sizeBytes ? <span className="shrink-0 text-xs">Size unknown</span>
                  : <span dir="ltr" className="shrink-0 text-xs tabular-nums">{bytes(item.sizeBytes)}</span>}
              </span>
              <span className="block text-xs"><PathSource source={item.source} /></span>
              {item.admin && <span className="block text-xs text-(--iux-danger)">Needs your administrator password and is deleted permanently.</span>}
            </span>
          </label>
        </li>)}
      </ul>
      {shown.length < group.items.length && <button type="button" className="iux-btn mt-2" data-variant="ghost" onClick={() => setAll(true)}>
        <span>Show all</span> <span dir="ltr" className="tabular-nums">{group.items.length}</span>
      </button>}
    </div>}
  </li>;
}

/** One bento tile: a bordered card with an optional heading row. */
function Tile({ className = "", title, aside, children }: { className?: string; title?: string; aside?: ReactNode; children: ReactNode }) {
  return <section className={`flex min-w-0 flex-col rounded-xl border border-(--iux-border) bg-(--iux-card) p-4 ${className}`}>
    {title && <div className="mb-2 flex items-center gap-2">
      <h3 className="min-w-0 flex-1 truncate text-xs font-medium uppercase tracking-wide text-(--iux-muted-foreground)">{title}</h3>
      {aside}
    </div>}
    {children}
  </section>;
}

/**
 * Plan confirmation: a near full-screen dialog with focus containment. A fixed
 * header and action bar frame a scrolling bento grid of the plan summary, the
 * items that will be cleaned and the items that will be left alone. The dialog
 * stays open through verify and clean so a long run has visible progress.
 */
export function ConfirmDialog({
  plan, planUsed, now, busy, error, job, result, impacts, untickProtected, onRun, onClose, onCancel, onChangeMode
}: {
  plan: CleanupPlan; planUsed: boolean; now: number; busy: boolean; error: string;
  job?: CleanupJob | null; result?: CleanupResult | null;
  /** Catalog id → what removing it breaks, for the high-risk confirmation. */
  impacts?: Map<string, string>;
  /** Start high-risk items unticked: the selection behind this plan was made in bulk. */
  untickProtected?: boolean;
  onRun: (selection: CleanupSelection) => void; onClose: () => void; onCancel?: () => void;
  onChangeMode?: (mode: "trash" | "delete") => void;
}) {
  const box = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    box.current?.showModal();
    box.current?.focus();
    return () => {
      if (box.current?.open) box.current.close();
      document.body.style.overflow = previousOverflow;
      prev?.focus();
    };
  }, []);
  const ready = useMemo(() => plan.items.filter((item) => item.status === "ready"), [plan]);
  const groups = useMemo(() => groupReady(ready), [ready]);
  // Only the user's changes are stored, keyed by path, so they survive a rebuilt plan.
  const [choices, setChoices] = useState<Map<string, boolean>>(() => new Map());
  const [asking, setAsking] = useState(false);
  useEffect(() => { setAsking(false); }, [plan.planId]);
  const selectable = ready.every((item) => item.id !== undefined);
  const picked = (item: PlanItem) => choices.get(itemKey(item)) ?? !(untickProtected && item.protected);
  // Unlisted empty items follow their entry: left out only when all its listed rows are.
  const entryOff = new Set(groups.filter((group) => !group.items.some(picked)).map((group) => group.id));
  const chosen = selectable ? ready.filter((item) => isListed(item) ? picked(item) : !entryOff.has(item.entryId)) : ready;
  const everything = chosen.length === ready.length;
  const chosenBytes = everything ? plan.totals.bytes : chosen.reduce((sum, item) => sum + item.sizeBytes, 0);
  const risky = chosen.filter((item) => item.protected);
  const adminCount = chosen.filter((item) => item.admin).length;
  const emptyCount = chosen.filter((item) => !isListed(item)).length;
  const pick = (items: PlanItem[], on: boolean) => setChoices((old) => {
    const next = new Map(old);
    for (const item of items) next.set(itemKey(item), on);
    return next;
  });
  const run = (confirmProtected: boolean) => onRun({
    ...(everything ? {} : { itemIds: chosen.map((item) => item.id!) }),
    ...(confirmProtected ? { confirmProtected } : {})
  });
  const skipped = useMemo(() => groupSkipped(plan.items.filter((item) => item.status !== "ready")), [plan]);
  const skippedCount = plan.items.length - ready.length;
  const largest = groups[0]?.bytes ?? 0;
  const expired = plan.expiresAt <= now;
  const running = job?.state === "running";
  const planning = running && job?.kind === "plan";
  const cleaning = running && job?.kind === "clean";
  const failed = job?.state === "failed" && (job.kind === "clean" || job.kind === "plan");
  const done = !!result && result.planId === plan.planId && (job?.kind === "clean" ? job.state !== "running" : true);
  const blocked = expired || planUsed || !chosen.length || busy || running || done;
  // A plan that failed, ran or timed out can never run again, so offer its replacement.
  const stale = !done && !running && (failed || expired || planUsed);
  const trash = plan.mode === "trash";
  const phase = String(job?.progress?.phase ?? (planning ? "planning" : "verifying"));
  const doneCount = Number(job?.progress?.itemsDone ?? job?.progress?.pathsDone ?? 0);
  const totalCount = Number(job?.progress?.itemsTotal ?? job?.progress?.pathsTotal ?? 0);
  // Rounded down: 100% must mean every path is done.
  const percent = totalCount > 0 ? Math.min(100, Math.floor((doneCount / totalCount) * 100)) : 0;
  const filesSeen = Number(job?.progress?.filesSeen ?? 0);
  const bytesSeen = Number(job?.progress?.bytesSeen ?? 0);
  const [stopping, setStopping] = useState(false);
  useEffect(() => { setStopping(false); }, [job?.id, job?.state, error]);
  const currentPath = String(job?.progress?.currentPath ?? "");
  const working = planning || cleaning;

  return <><dialog ref={box} tabIndex={-1} aria-labelledby="cleanup-confirm-title"
    className="iux-dialog m-auto h-dvh w-full flex-col overflow-y-auto open:flex sm:h-[calc(100dvh-3rem)] sm:w-[calc(100%-3rem)] sm:max-w-6xl sm:rounded-2xl"
    onCancel={(event) => { if (working) event.preventDefault(); }}
    onClose={() => { if (!working) onClose(); }} onKeyDown={keepModalFocus}
    onMouseDown={(event) => {
      if (working) return;
      const rect = event.currentTarget.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) {
        event.preventDefault();
        onClose();
      }
    }}>
    <header className="flex shrink-0 items-start gap-3 border-b border-(--iux-border) px-5 py-4">
      <div className="min-w-0 flex-1">
        <h2 id="cleanup-confirm-title" className="text-base font-semibold">Confirm cleanup</h2>
        <p className="mt-0.5 text-xs text-(--iux-muted-foreground)">Review what will be removed before running.</p>
      </div>
      <button type="button" className="iux-btn" data-variant="ghost" aria-label="Close" title="Close" onClick={onClose} disabled={working}>
        <XIcon size={16} aria-hidden="true" />
      </button>
    </header>

    <div className="iux-scroll min-h-32 flex-1 overflow-y-auto overscroll-contain p-4 sm:p-5">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {/* While a replacement plan builds, the old one is not shown: it is about to change. */}
        {!planning && <>
        <Tile className="col-span-2 justify-between md:row-span-2">
          <p className="text-xs font-medium uppercase tracking-wide text-(--iux-muted-foreground)">{trash ? "Size to move to Trash" : "Space to free"}</p>
          <p dir="ltr" className="mt-3 text-4xl font-semibold tabular-nums sm:text-5xl">{bytes(chosenBytes)}</p>
          <p className="mt-3 text-sm"><span dir="ltr" className="font-semibold tabular-nums">{everything ? plan.totals.ready : chosen.length}</span> <span>items</span></p>
        </Tile>
        <Tile>
          <span className="text-(--iux-success)"><CheckCircleIcon size={20} aria-hidden="true" /></span>
          <p dir="ltr" className="mt-2 text-2xl font-semibold tabular-nums">{ready.length}</p>
          <p className="text-xs text-(--iux-muted-foreground)">Ready</p>
        </Tile>
        <Tile>
          <span className="text-(--iux-muted-foreground)"><PauseCircleIcon size={20} aria-hidden="true" /></span>
          <p dir="ltr" className="mt-2 text-2xl font-semibold tabular-nums">{skippedCount}</p>
          <p className="text-xs text-(--iux-muted-foreground)">Skipped</p>
        </Tile>
        <Tile className={`col-span-2 ${trash ? "" : "border-(--iux-danger)/50 bg-(--iux-danger)/5"}`}>
          <div className="flex items-center gap-3">
            <span className={trash ? "text-[#f36c21]" : "text-(--iux-danger)"}>
              {trash ? <TrashIcon size={22} aria-hidden="true" /> : <WarningIcon size={22} aria-hidden="true" />}
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-medium">{trash ? "Move to Trash" : "Delete permanently"}</p>
              {trash ? <p className="text-xs text-(--iux-muted-foreground)">Items can be restored from the Trash.</p>
                : <p className="text-xs text-(--iux-danger)">Deleting permanently cannot be undone.</p>}
              {trash && adminCount > 0 && <p className="mt-1 text-xs text-(--iux-danger)">Administrator items skip the Trash and cannot be restored.</p>}
              {onChangeMode && !working && !done && <button type="button" className="iux-btn mt-2" data-variant="ghost" disabled={busy}
                onClick={() => onChangeMode(trash ? "delete" : "trash")}>
                {trash ? "Delete permanently instead" : "Use Trash instead"}
              </button>}
            </div>
          </div>
        </Tile>
        </>}

        {working && <Tile className="col-span-2 md:col-span-4" title={planning ? "Building the plan" : phase === "verifying" ? "Checking the plan" : trash ? "Moving to Trash" : "Deleting permanently"}>
          <div className="h-1.5 overflow-hidden rounded-full bg-(--iux-muted)" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent} aria-label="Cleanup progress">
            <span className="block h-full rounded-full bg-[#f36c21] transition-[width]" style={{ width: `${percent}%` }} />
          </div>
          <p className="mt-2 text-sm" role="status" aria-live="polite">
            <span dir="ltr" className="tabular-nums">{totalCount ? `${percent}% · ${doneCount} / ${totalCount}` : "Starting…"}</span>
            {phase === "verifying" && <span className="text-(--iux-muted-foreground)"> · nothing has been moved yet</span>}
          </p>
          {planning && filesSeen > 0 && <p className="mt-1 text-xs text-(--iux-muted-foreground)">
            <span dir="ltr" className="tabular-nums">{filesSeen}</span> <span>files</span> · <span dir="ltr" className="tabular-nums">{bytes(bytesSeen)}</span>
          </p>}
          {currentPath && <p className="mt-1 truncate text-xs text-(--iux-muted-foreground)" dir="ltr" translate="no" title={currentPath}>{currentPath}</p>}
        </Tile>}

        {done && result && <Tile className="col-span-2 md:col-span-4" title="Clean finished">
          <p className="text-sm">
            <span dir="ltr" className="font-semibold tabular-nums">{bytes(result.totals.bytes)}</span>
            {result.mode !== "trash" ? " deleted permanently." : result.totals.deleted ? " removed. Items moved to Trash are not yet freed." : " moved to Trash, not yet freed."}
          </p>
          <p className="mt-1 text-xs text-(--iux-muted-foreground)">
            {result.totals.trashed ? `${result.totals.trashed} trashed` : ""}{result.totals.deleted ? `${result.totals.trashed ? " · " : ""}${result.totals.deleted} deleted` : ""}
            {result.totals.skipped ? ` · ${result.totals.skipped} skipped` : ""}{result.totals.failed ? ` · ${result.totals.failed} failed` : ""}
          </p>
        </Tile>}

        {!planning && <Tile title="Ready to clean" className={`col-span-2 self-start ${skipped.length ? "" : "md:col-span-4"}`}
          aside={<span dir="ltr" className="text-xs tabular-nums text-(--iux-muted-foreground)">{bytes(chosenBytes)}</span>}>
          {selectable && !done && !working && groups.length > 0 && <div className="mb-1 flex gap-2">
            <button type="button" className="iux-btn" data-variant="ghost" disabled={everything} onClick={() => pick(ready, true)}>Select all</button>
            <button type="button" className="iux-btn" data-variant="ghost" disabled={!chosen.length} onClick={() => pick(ready, false)}>Select none</button>
          </div>}
          {groups.length ? <ul className="-mx-1 divide-y divide-(--iux-border)">
            {groups.map((group) => <ReadyGroup key={`${plan.planId}-${group.id}`} group={group} largest={largest}
              picked={picked} onPick={selectable && !done && !working ? pick : undefined} />)}
          </ul> : <Empty>{ready.length ? "Only empty items are ready." : "Nothing is ready to clean."}</Empty>}
          {emptyCount > 0 && <p className="mt-2 text-xs text-(--iux-muted-foreground)">
            <span>Empty items not listed, still cleaned:</span> <span dir="ltr" className="tabular-nums">{emptyCount}</span>
          </p>}
        </Tile>}

        {!planning && skipped.length > 0 && <Tile title="Skipped" className="col-span-2 self-start"
          aside={<span dir="ltr" className="text-xs tabular-nums text-(--iux-muted-foreground)">{skippedCount}</span>}>
          <ul className="-mx-1 divide-y divide-(--iux-border)">
            {skipped.map(({ item, reason, count }, index) => <li key={`${item.entryId}-${index}`} className="flex items-start gap-2 px-1 py-2.5 text-sm">
              <div className="min-w-0 flex-1">
                <p className="truncate font-medium">{item.entryName}</p>
                <p className="break-words text-xs text-(--iux-muted-foreground)">{reason}</p>
              </div>
              {count > 1 && <span dir="ltr" className="iux-badge shrink-0 tabular-nums" data-variant="secondary">×{count}</span>}
            </li>)}
          </ul>
        </Tile>}
      </div>
    </div>

    <footer className="flex shrink-0 flex-wrap items-center gap-3 border-t border-(--iux-border) px-5 py-3">
      <div className="min-w-0 flex-1 text-sm">
        {error || (failed && job?.error) ? <Status value={{ ok: false, text: error || job?.error || "The cleanup job failed." }} />
          : working ? <p className="text-xs text-(--iux-muted-foreground)">{phase === "verifying" ? "Re-checking every path. Finder Trash stays empty until this finishes." : "Working through the plan."}</p>
          : done ? <p className="text-xs text-(--iux-muted-foreground)">Items on other volumes go to that volume's Trash, not always the Dock one.</p>
          : planUsed ? <p>This plan was already run. Build a new plan.</p>
          : expired ? <p>This plan expired. Build a new plan.</p>
          : ready.length > 0 && !chosen.length ? <p role="status">Nothing is selected. Tick at least one item.</p>
          : <p className="text-xs text-(--iux-muted-foreground)">expires in {Math.max(0, Math.ceil(plan.expiresAt - now))} seconds</p>}
      </div>
      {working ? <button type="button" className="iux-btn" disabled={!onCancel || stopping} onClick={() => { setStopping(true); onCancel?.(); }}>{stopping ? "Stopping…" : "Stop"}</button>
        : <button type="button" className="iux-btn" onClick={onClose}>{done || failed ? "Close" : "Back"}</button>}
      {stale && onChangeMode ? <button type="button" className="iux-btn" data-variant="primary" disabled={busy} onClick={() => onChangeMode(plan.mode)}>Build a new plan</button>
        : !done && <button type="button" className="iux-btn" data-variant="primary" disabled={blocked}
          onClick={() => { if (risky.length) setAsking(true); else run(false); }}>Run clean</button>}
    </footer>
  </dialog>
  {asking && !done && !working && <ProtectedConfirm items={risky} impacts={impacts} permanent={!trash} disabled={blocked}
    onClose={() => setAsking(false)} onConfirm={() => { setAsking(false); run(true); }} />}
  </>;
}
