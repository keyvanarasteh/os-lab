/**
 * Windows Apps Lab roadmap (WINMIR-xx): the parity items that are still open against the macOS
 * lab. Everything here builds on what already ships — the native mirror, UI Automation reads,
 * the single-owner arm lock, the confirm gate, the allowlist and the daily audit trail — and
 * follows docs/UX_READINESS.md: no task may post input or read windows without saying so, and a
 * Windows-only claim is never written as verified from another platform.
 *
 * Status on 2026-11-28: element tree, diff overlay, click/input, paste, UIPI refusal, frame
 * verification, the read-only MCP tools, the capabilities entries, the CLI wrapper and the policy
 * allowlist are in code. The items below are the rest.
 */
import type { TodoTask } from "./contribute-page";

type WinLabTask = Omit<TodoTask, "category" | "categoryLabel" | "reference" | "suggestedBranch"> & {
  reference?: string;
};

const tasks: WinLabTask[] = [
  {
    id: "WINMIR-07",
    title: "Element read, set and perform",
    priority: "High",
    effort: "Medium",
    summary:
      "Read one control's value and state, write its value and run one advertised action under the arm lock, the allowlist and the audit row, the way the macOS lab does with ax_read, ax_set and ax_perform.",
    deliverables: [
      "winapps_element_read: value, automation id, class, help text and toggle, expand or selection state of one control",
      "winapps_element_set and winapps_element_perform: armed, previewed, confirmed, audited without recording the typed value",
      "Panel shows the control's current value next to the action and refuses when the element moved since the read",
    ],
    targetPaths: ["console/winapps.py", "android-lab/lab/web_ui.py", "dashboard/src/views/winapps-app-mirror.tsx"],
  },
  {
    id: "WINMIR-10a",
    title: "Menu bar and focused element",
    priority: "Medium",
    effort: "Small–Medium",
    summary:
      "Surface the UI Automation menu bar and the focused control, read-only, and say when a Win32 menu bar is closed instead of showing an empty menu.",
    deliverables: [
      "winapps_menubar: menu bar, menus and items with enabled state and an explicit open or closed answer",
      "winapps_focused_element: the focused control with role, label and window-relative bounds",
      "Panel lists both under the same restricted-window and allowlist checks as the element tree",
    ],
    targetPaths: ["console/winapps.py", "android-lab/lab/web_ui.py", "dashboard/src/views/winapps-app-mirror.tsx"],
  },
  {
    id: "WINMIR-10b",
    title: "Child windows and modal dialogs",
    priority: "High",
    effort: "Medium",
    summary:
      "List every top-level window of the selected process, flag dialogs, and refuse input while a modal prompt of that process sits in front of the mirrored window.",
    deliverables: [
      "winapps_child_windows: top-level windows of one process with class, dialog flag and bounds",
      "The mirror offers to switch to the dialog instead of driving an obscured parent",
      "Input refuses with MODAL_BLOCKING while another window of the same process is foreground",
    ],
    targetPaths: ["console/winapps.py", "console/winapps_input_gate.py", "android-lab/lab/web_ui.py"],
  },
  {
    id: "WINMIR-05",
    title: "Deep-inspect sessions",
    priority: "Medium",
    effort: "Large",
    summary:
      "Keep a bounded session per window with the element history and the audit rows, so a report can cite the same control across reads that re-enumerate the tree.",
    deliverables: [
      "Session start, step and stop bounded in time and memory, one per window, ended by the panic stop",
      "Stable element identity across reads with a documented fallback when the runtime id is absent",
      "Session transcript the dashboard can show and the agent cannot edit",
    ],
    targetPaths: ["console/winapps.py", "android-lab/lab/web_ui.py", "dashboard/src/views/winapps-app-mirror.tsx"],
  },
  {
    id: "WINMIR-03",
    title: "Multi-monitor and mixed-DPI coordinates",
    priority: "High",
    effort: "Medium",
    summary:
      "Make capture and SendInput agree on physical pixels across 100, 150 and 200 percent scales, windows that span monitors and desktops with a negative origin, and report the layout in the doctor.",
    deliverables: [
      "Coordinates validated against the virtual desktop before SendInput, with the monitor layout reported",
      "Capture and hotspot maths exercised for mixed scales and a monitor left of the primary one",
      "Doctor reports the monitor layout and the DPI the console believes it is using",
    ],
    targetPaths: ["console/winapps.py", "win-lab/VERIFY.md"],
  },
  {
    id: "WINMIR-04b",
    title: "Capture gaps named, not black frames",
    priority: "Medium",
    effort: "Medium",
    summary:
      "Detect occluded, GPU-rendered, UWP and capture-excluded windows, name the reason for the bad frame and keep UI Automation reads working.",
    deliverables: [
      "A capture report per window: method tried, black-frame detection, and the DWM exclusion answer",
      "The mirror says the window cannot be captured instead of showing a black rectangle",
      "VERIFY.md records which apps were tried, by name, on which Windows build",
    ],
    targetPaths: ["console/winapps.py", "win-lab/VERIFY.md"],
  },
  {
    id: "WINMIR-06b",
    title: "Durable audit panel and readiness card",
    priority: "Medium",
    effort: "Small–Medium",
    summary:
      "Show the daily audit rows with their refusal codes, and replace the one-line unavailable state with the three checks that fail, the doctor command and a retry.",
    deliverables: [
      "Audit panel reads the audit endpoint and shows kind, code, app and time with the persistent flag",
      "Readiness card names the failing check and the command that reports it, and offers a retry",
      "Both escape every value and render empty, error and trimmed states",
    ],
    targetPaths: ["dashboard/src/views/winapps-app-mirror.tsx", "console/winapps_guard.py"],
  },
  {
    id: "WINMIR-12c",
    title: "Windows Apps tests on a real Windows runner",
    priority: "High",
    effort: "Medium",
    summary:
      "Run the winapps unit suite and one Notepad smoke test on a Windows runner, so a wrong COM slot or a DPI regression fails CI instead of the operator.",
    deliverables: [
      "pytest for console/winapps*.py on windows-latest in the windows workflow",
      "One smoke test against a throwaway Notepad window: inventory, tree read, screenshot and a click refused while unarmed",
      "The staged runtime pack includes console/winapps.py and cargo test covers the bundle list",
    ],
    targetPaths: [".github/workflows/windows.yml", "app/scripts/stage-runtime.mjs", "win-lab/VERIFY.md"],
  },
];

export const WIN_LAB_TASKS: TodoTask[] = tasks.map((t) => ({
  ...t,
  category: "os",
  categoryLabel: "Windows Apps Lab",
  reference: t.reference ?? "win-lab/PLAN-winapps-parity.md",
  deliverables: [
    ...t.deliverables,
    "VERIFY.md entry with the commands run and their output; anything not run on Windows is reported as unverified",
  ],
  suggestedBranch: `feat/${t.id.toLowerCase()}`,
}));
