/* Shared helpers for the MCP widgets and apps of every lab; mcp_ui injects this
 * file where a widget declares the kit placeholder (the MCP_KIT marker; the Web
 * Sec widgets still declare their older WEBSEC_KIT marker, which injects the
 * same file).
 *
 * Everything a scan reports comes from an untrusted target (titles, host names,
 * response headers, evidence), so every value goes through esc() before it is
 * placed in the DOM. The widgets stay self-contained: no network, no CDN, no
 * host-specific API beyond window.__oslabUi from the bridge.
 */
(function () {
  "use strict";

  function esc(value) {
    if (value === null || value === undefined) return "";
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function num(value) {
    var number = Number(value);
    return isFinite(number) ? number.toLocaleString() : "—";
  }

  function chip(text, tone) {
    var toneClass = tone === "ok" || tone === "warn" || tone === "bad" ? " " + tone : "";
    return '<span class="chip' + toneClass + '">' + esc(text) + "</span>";
  }

  function gradeChip(grade) {
    var text = String(grade || "—").toUpperCase();
    var tone = text === "—" ? "" : text.charAt(0) === "A" ? "ok" : text.charAt(0) === "B" ? "" : text.charAt(0) === "C" ? "warn" : "bad";
    return chip(text, tone);
  }

  var SEVERITIES = ["critical", "high", "medium", "low", "info"];

  function severityTone(severity) {
    var value = String(severity || "").toLowerCase();
    return value === "critical" || value === "high" ? "bad" : value === "medium" ? "warn" : "";
  }

  function severityList(summary) {
    var totals = summary || {};
    return SEVERITIES.map(function (severity) {
      return '<span class="chip ' + severityTone(severity) + '">' + esc(severity) + " " + num(totals[severity] || 0) + "</span>";
    }).join(" ");
  }

  function empty(message) {
    return '<p class="empty">' + esc(message) + "</p>";
  }

  function notice(message, tone) {
    return '<p class="notice ' + esc(tone || "warn") + '">' + esc(message) + "</p>";
  }

  /** Which state a tool result is in, so a widget never draws a blank card. */
  function stateOf(output) {
    if (!output || typeof output !== "object" || !Object.keys(output).length) return "empty";
    if (output.error || output.code) return "error";
    if (output.refused) return "refused";
    return "ready";
  }

  function failure(output) {
    var text = output && (output.error || output.message) ? output.error || output.message : "The tool returned an error.";
    return notice(text, "bad");
  }

  /** Draw on every host update; a render error becomes a message, never an empty frame.
   * The second argument is the call's input (when the host replays it), so a widget can
   * offer a Refresh that sends the arguments its tool requires. */
  function mount(render) {
    var root = document.getElementById("root");
    function draw(state) {
      var output = (state && state.output) || {};
      var input = (state && state.input) || null;
      try {
        root.innerHTML = render(output, input);
      } catch (err) {
        root.innerHTML = notice("This result could not be shown.", "bad") + "<pre>" + esc(err && err.message) + "</pre>";
      }
    }
    if (window.__oslabUi && typeof window.__oslabUi.onUpdate === "function") {
      window.__oslabUi.onUpdate(draw);
    } else {
      root.innerHTML = empty("Waiting for a host to send data…");
    }
  }

  function callTool(name, args) {
    if (!window.__oslabUi) return;
    window.__oslabUi.callTool(name, args || {});
  }

  // The widgets use the host's CSS variables; these overrides only cover the colour chips
  // and notices, which a host theme cannot recolour on its own.
  function applyTheme() {
    if (document.getElementById("websec-kit-theme")) return;
    var style = document.createElement("style");
    style.id = "websec-kit-theme";
    style.textContent = [
      ":root[data-theme='dark'] body{color:#e8e6e0;background:#1e1e1c}",
      ":root[data-theme='dark'] h2,:root[data-theme='dark'] .muted,:root[data-theme='dark'] .empty{color:#a8a6a0}",
      ":root[data-theme='dark'] .row{border-color:#33322f}",
      ":root[data-theme='dark'] .chip{background:#2b2a27;color:#e8e6e0}",
      ":root[data-theme='dark'] .chip.ok{background:#20402a;color:#c9f2d4}",
      ":root[data-theme='dark'] .chip.warn{background:#4a3413;color:#ffe3b3}",
      ":root[data-theme='dark'] .chip.bad{background:#4a1f1f;color:#ffc9c9}",
      ":root[data-theme='dark'] button{background:#2b2a27;color:#e8e6e0;border-color:#3d3c38}",
      ":root[data-theme='dark'] button.primary{background:#f36c21;border-color:#f36c21;color:#1a1a19}",
      ":root[data-theme='dark'] .notice.warn{background:#4a3413;color:#ffe3b3}",
      ":root[data-theme='dark'] .notice.bad{background:#4a1f1f;color:#ffc9c9}"
    ].join("\n");
    document.head.appendChild(style);
  }
  applyTheme();

  /** A button's own result arrives in the same view: say what happened and offer a reload. */
  function actionResult(output, reloadTool) {
    var out = output || {};
    var text = typeof out.deleted === "number" ? "Deleted " + out.deleted + " stored run(s)."
      : typeof out.favourite === "boolean" ? (out.favourite ? "Marked as a favourite: " : "Removed from favourites: ") + (out.name || "")
      : typeof out.queued === "boolean" ? (out.queued ? "The monitor check is queued." : "The monitor check ran.")
      : out.state && out.id ? "Job " + out.id + " is " + out.state + "."
      : "The action returned a result.";
    setTimeout(function () {
      var button = document.getElementById("websec-reload");
      if (button) button.onclick = function () { callTool(reloadTool, {}); };
    }, 0);
    return notice(text, "warn") + '<p><button id="websec-reload">Reload this view</button></p>';
  }

  window.__oslabKit = {
    actionResult: actionResult,
    esc: esc,
    num: num,
    chip: chip,
    gradeChip: gradeChip,
    severityTone: severityTone,
    severityList: severityList,
    SEVERITIES: SEVERITIES,
    empty: empty,
    notice: notice,
    stateOf: stateOf,
    failure: failure,
    mount: mount,
    callTool: callTool
  };
  // The Web Sec widgets predate the general kit and keep their old global name.
  window.__oslabWebsec = window.__oslabKit;
})();
