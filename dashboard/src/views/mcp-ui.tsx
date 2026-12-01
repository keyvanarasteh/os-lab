/**
 * Compact pieces of the MCP servers page: one row per client, with its state and
 * actions on the line and everything else (commands, JSON configs, notes) behind a
 * question-mark button that opens a dialog.
 */
import { useEffect, useRef, useState, type ReactNode } from "react";
import { QuestionIcon } from "@phosphor-icons/react";
import { Badge, CopyButton, IconButton, Modal, type Tone } from "../components/ui";

export const message = (error: unknown) => (error instanceof Error ? error.message : String(error));

export function Action({ label, onClick, disabled, primary }: { label: string; onClick: () => void; disabled?: boolean; primary?: boolean }) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      className={`iux-touch-target rounded-md border px-2.5 py-1 text-xs disabled:cursor-not-allowed disabled:opacity-50 ${primary ? "border-transparent bg-(--iux-foreground) text-(--iux-card)" : "border-(--iux-border) hover:bg-(--iux-muted)"}`}
    >
      {label}
    </button>
  );
}

export function Terminal({ command }: { command: string }) {
  return (
    <div className="flex items-start gap-2 rounded-md border border-(--iux-border) p-3">
      <pre translate="no" className="iux-scroll min-w-0 flex-1 overflow-auto text-xs leading-relaxed">{command}</pre>
      <CopyButton text={command} label="Copy command" />
    </div>
  );
}

export function Snippet({ label, text }: { label: string; text: string }) {
  return (
    <div className="rounded-md border border-(--iux-border) p-3">
      <div className="mb-2 flex items-center gap-2">
        <h3 className="text-sm font-medium">{label}</h3>
        <span className="ms-auto"><CopyButton text={text} label="Copy snippet" /></span>
      </div>
      <pre translate="no" className="iux-scroll max-h-64 overflow-auto text-xs leading-relaxed">{text}</pre>
    </div>
  );
}

/** A question-mark button that opens its guide in a dialog. */
export function HelpButton({ name, description, children }: { name: string; description?: ReactNode; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <IconButton label={`Help: ${name}`} expanded={open} onClick={() => setOpen(true)}>
        <QuestionIcon size={16} />
      </IconButton>
      {open ? (
        <Modal title={name} description={description} onClose={() => setOpen(false)}>
          <div className="flex flex-col gap-3">{children}</div>
        </Modal>
      ) : null}
    </>
  );
}

export function State({ tone, label, version }: { tone: Tone; label: string; version?: string | null }) {
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5 text-xs">
      <Badge tone={tone}>{label}</Badge>
      {version ? <span translate="no" className="text-(--iux-muted-foreground)">{version}</span> : null}
    </span>
  );
}

/** Runs `check` each time the page's "check all" button is pressed. */
export function useCheckSignal(signal: number, check: () => void) {
  const latest = useRef(check);
  latest.current = check;
  useEffect(() => { if (signal > 0) latest.current(); }, [signal]);
}

export function ClientRow({ id, name, hint, state, actions, help, children }: {
  id: string; name: string; hint?: string; state?: ReactNode; actions?: ReactNode; help?: ReactNode; children?: ReactNode;
}) {
  return (
    <div id={id} className="flex flex-col gap-1.5 px-3 py-2">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <h3 className="text-sm font-medium" title={hint}>{name}</h3>
        {state}
        <div className="ms-auto flex flex-wrap items-center gap-1.5">{actions}{help}</div>
      </div>
      {children}
    </div>
  );
}
