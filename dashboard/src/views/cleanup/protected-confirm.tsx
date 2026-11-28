/**
 * The second confirmation for a run that holds high-risk or administrator items: it lists what
 * breaks, per catalog entry, and keeps the run button disabled until the box is ticked.
 */
import { useEffect, useRef, useState } from "react";
import { WarningIcon } from "@phosphor-icons/react";
import { keepModalFocus } from "../../components/ui";
import type { CleanupPlan } from "../../lib/api";
import { bytes } from "./format";

type PlanItem = CleanupPlan["items"][number];

function byEntry(items: PlanItem[]) {
  const groups = new Map<string, { id: string; name: string; bytes: number; count: number; admin: number }>();
  for (const item of items) {
    let group = groups.get(item.entryId);
    if (!group) groups.set(item.entryId, group = { id: item.entryId, name: item.entryName, bytes: 0, count: 0, admin: 0 });
    group.bytes += item.sizeBytes;
    group.count += 1;
    if (item.admin) group.admin += 1;
  }
  return [...groups.values()].sort((a, b) => b.bytes - a.bytes);
}

export function ProtectedConfirm({ items, impacts, permanent, disabled, onConfirm, onClose }: {
  /** The selected protected items. */
  items: PlanItem[];
  /** Catalog id → what removing it breaks. */
  impacts?: Map<string, string>;
  /** The plan deletes instead of moving to the Trash. */
  permanent: boolean;
  disabled: boolean;
  onConfirm: () => void;
  onClose: () => void;
}) {
  const box = useRef<HTMLDialogElement>(null);
  const [understood, setUnderstood] = useState(false);
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    box.current?.showModal();
    box.current?.focus();
    return () => {
      if (box.current?.open) box.current.close();
      prev?.focus();
    };
  }, []);
  const admin = items.some((item) => item.admin);

  return <dialog ref={box} tabIndex={-1} aria-labelledby="cleanup-protected-title" onClose={onClose} onKeyDown={keepModalFocus}
    className="iux-dialog m-auto max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] max-w-lg flex-col rounded-2xl p-5 open:flex">
    <div className="flex items-start gap-3">
      <span className="text-(--iux-danger)"><WarningIcon size={22} aria-hidden="true" /></span>
      <div className="min-w-0">
        <h2 id="cleanup-protected-title" className="text-base font-semibold">Remove high-risk items?</h2>
        <p className="mt-0.5 text-xs text-(--iux-muted-foreground)">Removing these can break installed tools, lose settings or disrupt running apps.</p>
      </div>
    </div>
    <ul className="iux-scroll mt-3 min-h-16 flex-1 divide-y divide-(--iux-border) overflow-y-auto rounded-md border border-(--iux-border)">
      {byEntry(items).map((group) => <li key={group.id} className="px-3 py-2.5 text-sm">
        <div className="flex items-baseline gap-2">
          <span className="min-w-0 flex-1 font-medium">{group.name}</span>
          {group.count > 1 && <span dir="ltr" className="iux-badge shrink-0 tabular-nums" data-variant="secondary">×{group.count}</span>}
          <span dir="ltr" className="shrink-0 tabular-nums">{bytes(group.bytes)}</span>
        </div>
        {impacts?.get(group.id) && <p className="mt-1 text-xs text-(--iux-muted-foreground)">{impacts.get(group.id)}</p>}
        {group.admin > 0 && <p className="mt-1 text-xs text-(--iux-danger)">Needs your administrator password and is deleted permanently.</p>}
      </li>)}
    </ul>
    {permanent ? <p className="mt-3 text-xs text-(--iux-danger)">Deleting permanently cannot be undone.</p>
      : admin && <p className="mt-3 text-xs text-(--iux-danger)">Administrator items skip the Trash and cannot be restored.</p>}
    <label className="mt-3 flex cursor-pointer items-start gap-2 text-sm">
      <input type="checkbox" className="mt-0.5 size-4 shrink-0 accent-[#f36c21]" checked={understood} onChange={(event) => setUnderstood(event.target.checked)} />
      <span>I understand what can break and want to remove these items.</span>
    </label>
    <div className="mt-4 flex flex-wrap justify-end gap-2">
      <button type="button" className="iux-btn" onClick={onClose}>Cancel</button>
      <button type="button" className="iux-btn" data-variant="primary" disabled={!understood || disabled} onClick={onConfirm}>Remove selected</button>
    </div>
  </dialog>;
}
