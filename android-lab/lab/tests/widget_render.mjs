/**
 * Renders one MCP widget's inline script against a stub host and prints what it produced.
 *
 *   node widget_render.mjs <widget.html> <payload-json> [elementIdToClick] [input-json]
 *
 * The stub implements only what a widget is allowed to use: window.__oslabUi.onUpdate,
 * callTool, bytes, and document.getElementById returning a node with innerHTML and onclick.
 * The widget never sees a real browser, but it runs its real parsing, escaping and layout code
 * with real tool output, which is what the render tests need. `input-json` is the call's
 * arguments as a host replays them, so an action widget's Refresh can be exercised.
 */
import { readFileSync } from "node:fs";
import vm from "node:vm";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const [file, payloadJson, clickId, inputJson] = process.argv.slice(2);
if (!file || payloadJson === undefined) {
  console.error("usage: widget_render.mjs <widget.html> <payload-json> [elementIdToClick] [input-json]");
  process.exit(2);
}

// mcp_ui injects the shared widget kit where the HTML asks for it; mirror that
// so a kit-based widget runs here exactly as the host serves it.
const kitPath = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..", "console", "mcp_widgets", "_kit.js");
let html = readFileSync(file, "utf8");
for (const marker of ["<!-- WEBSEC_KIT -->", "<!-- MCP_KIT -->"]) {
  if (html.includes(marker)) {
    html = html.replace(marker, "<script>\n" + readFileSync(kitPath, "utf8") + "\n</script>");
  }
}
const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((match) => match[1]).join("\n");
if (!scripts.trim()) {
  console.error("the widget has no inline script");
  process.exit(2);
}

const nodes = new Map();
function node(id) {
  if (!nodes.has(id)) {
    nodes.set(id, {
      id,
      innerHTML: "",
      textContent: "",
      style: {},
      onclick: null,
      className: "",
      setAttribute() {},
      removeAttribute() {},
      appendChild() {},
      addEventListener() {}
    });
  }
  return nodes.get(id);
}

const document = {
  getElementById: (id) => node(id),
  querySelector: () => null,
  querySelectorAll: () => [],
  createElement: (tag) => node(`created:${tag}`),
  addEventListener() {},
  documentElement: { dataset: {}, style: {}, lang: "en" },
  head: { appendChild() {} },
  body: { appendChild() {}, style: {} }
};

const calls = [];
let listener = null;
const window = {
  document,
  addEventListener() {},
  __oslabUi: {
    onUpdate(fn) { listener = fn; },
    callTool(name, args) { calls.push({ name, args: args === undefined ? null : args }); return Promise.resolve(null); },
    bytes: (value) => String(value),
    setOutput(value) { if (listener) listener({ output: value, input: null, theme: "light" }); }
  }
};

const context = vm.createContext({
  window, document, JSON, Math, Date, String, Number, Boolean, Object, Array, RegExp, Promise,
  isNaN, parseInt, parseFloat, encodeURIComponent, decodeURIComponent, console,
  // Synchronous timers: a widget attaches its Refresh handler in a setTimeout(0),
  // and the harness must be able to click it right after the render.
  setTimeout: (fn) => { fn(); return 0; },
  clearTimeout: () => {}
});
vm.runInContext(scripts, context, { timeout: 5000 });
if (!listener) {
  console.error("the widget never registered an onUpdate listener");
  process.exit(3);
}

const payload = JSON.parse(payloadJson);
const callInput = inputJson === undefined ? null : JSON.parse(inputJson);
listener({ output: payload, input: callInput, theme: "light" });
const root = node("root").innerHTML;

let clicked = null;
if (clickId) {
  const target = nodes.get(clickId);
  if (!target || typeof target.onclick !== "function") {
    console.error(`the widget rendered no clickable #${clickId}`);
    process.exit(4);
  }
  target.onclick();
  clicked = clickId;
}

process.stdout.write(JSON.stringify({ html: root, calls, clicked }));
