/**
 * Disk care: emptying the Trash, the saved scan and the recommended settings.
 *
 * Emptying the Trash is the step that frees the space a clean moved there. It is
 * permanent, so it is its own preview and confirmation; nothing here runs on its
 * own. Public Pages never mounts these.
 */
import { useEffect, useRef, useState } from "react";
import { CLEANUP_CHANGED } from "./sync";

import { Section } from "../../components/ui";
import { InfoPopover } from "./info-popover";
import { api, formatBytes, message, type CleanupRecommendations, type CleanupScanCache, type CleanupTrashPreview } from "../../lib/api";

// @lat: [[cleanup-lab#Cleaner Pro (CLNP)#Disk guard]]

export function TrashCard() {
  const [preview, setPreview] = useState<CleanupTrashPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<number | null>(null);
  const [error, setError] = useState("");
  const busyRef = useRef(false);
  busyRef.current = busy;

  // A clean fills the Trash and a finished job changes it: a shown count must not go stale.
  const previewShown = useRef(false);
  previewShown.current = preview !== null;
  useEffect(() => {
    const onChanged = () => { if (previewShown.current && !busyRef.current) void check(); };
    window.addEventListener(CLEANUP_CHANGED, onChanged);
    return () => window.removeEventListener(CLEANUP_CHANGED, onChanged);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function check() {
    setBusy(true); setError(""); setDone(null);
    try { setPreview(await api.cleanupTrashPreview()); }
    catch (e) { setError(message(e)); }
    finally { setBusy(false); }
  }

  async function empty(previewId: string) {
    setBusy(true); setError("");
    try {
      let job = await api.cleanupTrashEmpty(previewId);
      while (job.state === "running") {
        await new Promise((resolve) => window.setTimeout(resolve, 650));
        job = await api.cleanupTrashJob(job.id);
      }
      if (job.state !== "done") setError(job.error ?? job.state);
      else setDone(job.result?.bytesFreed ?? 0);
    } catch (e) { setError(message(e)); }
    finally { setBusy(false); setPreview(null); }
  }

  return <Section id="cleanup-trash" title="Trash"
    action={<InfoPopover label="About the Trash">
      <p className="text-xs leading-relaxed">Cleaned items stay in the Trash and keep using space until it is emptied. Emptying it permanently deletes every item and cannot be undone.</p>
    </InfoPopover>}>
    <div className="flex flex-wrap items-center gap-2 text-sm">
      {preview === null ? <button type="button" className="iux-btn" data-variant="outline" disabled={busy} onClick={() => void check()}>Check</button>
        : !preview.candidateCount ? <span role="status">Empty</span>
          : <div role="alertdialog" aria-label="Empty Trash" aria-describedby="trash-warning trash-count" className="flex flex-wrap items-center gap-2">
            <p id="trash-warning" className="basis-full text-xs">Emptying the Trash permanently deletes every item in it. This cannot be undone.</p>
            <span id="trash-count" className="flex gap-2"><span data-no-translate className="tabular-nums">{preview.candidateCount}</span><span>items</span></span>
            <button type="button" className="iux-btn" data-variant="primary" disabled={busy} onClick={() => void empty(preview.previewId)}>Delete permanently</button>
            <button type="button" className="iux-btn" data-variant="ghost" disabled={busy} onClick={() => setPreview(null)}>Cancel</button>
          </div>}
      {done !== null ? <span role="status"><span>Emptied</span> <span data-no-translate>{done > 0 ? formatBytes(done) : ""}</span></span> : null}
    </div>
    {error ? <p role="alert" data-no-translate className="mt-2 break-words text-sm text-(--iux-danger)">{error}</p> : null}
  </Section>;
}

/** The last saved measurement, shown until this session has scanned. */
export function SavedScanNote() {
  const [cache, setCache] = useState<CleanupScanCache | null>(null);
  useEffect(() => {
    let alive = true;
    void api.cleanupScanCache().then((value) => { if (alive) setCache(value); }).catch(() => {});
    return () => { alive = false; };
  }, []);
  if (!cache?.available || !Array.isArray(cache.entries) || cache.measuredAt == null) return null;
  const total = cache.entries.reduce((sum, item) => sum + (item.sizeBytes ?? 0), 0);
  return <p className="text-xs text-(--iux-muted-foreground)">
    <span>Last saved scan</span>{" "}
    <span data-no-translate className="tabular-nums">{formatBytes(total)} · {new Date(cache.measuredAt * 1000).toLocaleString()}</span>
    {cache.entries.some((item) => item.stale) || cache.unmeasured.length
      ? <span className="ms-1">Some entries are out of date. Scan again before cleaning.</span> : null}
  </p>;
}

export function RecommendationsCard({ onApplied }: { onApplied: () => void }) {
  const [report, setReport] = useState<CleanupRecommendations | null>(null);
  const [busy, setBusy] = useState(false);
  const [applied, setApplied] = useState(false);
  const [error, setError] = useState("");

  async function show() {
    setBusy(true); setError(""); setApplied(false);
    try { setReport(await api.cleanupRecommendations()); }
    catch (e) { setError(message(e)); }
    finally { setBusy(false); }
  }
  async function apply() {
    setBusy(true); setError("");
    try {
      await api.cleanupRecommendationsApply(["monitor", "preferences", "bookmarks"]);
      setApplied(true); setReport(null); onApplied();
    } catch (e) { setError(message(e)); }
    finally { setBusy(false); }
  }
  const volume = report?.monitor?.config.volumes[0];

  return <Section id="cleanup-recommendations" title="Recommended settings" description="Monitor and quick-clean settings that fit this computer, from the last scan. Nothing changes until you apply them.">
    {report === null ? <button type="button" className="iux-btn" data-variant="outline" disabled={busy} onClick={() => void show()}>Show recommendation</button>
      : <div className="space-y-2 text-sm">
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
          <dt>Warn below</dt><dd data-no-translate className="tabular-nums">{formatBytes(report.disk.warningBytes)}</dd>
          <dt>Critical below</dt><dd data-no-translate className="tabular-nums">{volume?.criticalFreeBytes ? formatBytes(volume.criticalFreeBytes) : "—"}</dd>
          <dt>Check interval</dt><dd data-no-translate className="tabular-nums">{report.monitor.config.intervalSeconds} s</dd>
        </dl>
        <p className="font-medium">Quick clean items</p>
        <ul className="space-y-0.5">{(report.bookmarks ?? []).map((item) => <li key={item.entryId} data-no-translate>
          {item.name} · <span className="tabular-nums">{formatBytes(item.bytes)}</span>
        </li>)}</ul>
        <div className="flex gap-2">
          <button type="button" className="iux-btn" data-variant="primary" disabled={busy} onClick={() => void apply()}>Apply recommended settings</button>
          <button type="button" className="iux-btn" data-variant="ghost" disabled={busy} onClick={() => setReport(null)}>Cancel</button>
        </div>
      </div>}
    {applied ? <p role="status" className="mt-2 text-sm">Recommended settings applied.</p> : null}
    {error ? <p role="alert" data-no-translate className="mt-2 break-words text-sm text-(--iux-danger)">{error}</p> : null}
  </Section>;
}
