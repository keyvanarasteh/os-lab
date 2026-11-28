//! Injected JavaScript: the telemetry bootstrap and the eval/click/storage snippets.
//!
//! The bootstrap is registered as an initialization script, so it runs **before any
//! page script on every navigation**. All observations travel to the engine through
//! the wry IPC bridge as `{type, payload}` JSON messages.

/// The default telemetry bootstrap: console capture, error capture and fetch/XHR
/// wrapping, plus small helpers (`window.__weblab`) for cookies and storage.
pub const BOOTSTRAP_JS: &str = r#"(function () {
  if (window.__weblab) { return; }
  var send = function (type, payload) {
    try {
      var bridge = window.ipc || ((window.webkit || {}).messageHandlers || {}).ipc;
      if (bridge && bridge.postMessage) {
        bridge.postMessage(JSON.stringify({ type: type, payload: payload }));
      }
    } catch (e) { /* the bridge is best-effort by design */ }
  };
  var clip = function (value) {
    try {
      var text = typeof value === 'string' ? value : JSON.stringify(value);
      if (text && text.length > 8192) { text = text.slice(0, 8192) + '…[truncated]'; }
      return text;
    } catch (e) { return String(value); }
  };
  window.__weblab = {
    version: 1,
    report: function (type, payload) { send(type, payload); },
    cookies: function () { return document.cookie; },
    storage: function () {
      var snapshot = { local: {}, session: {} };
      try {
        for (var i = 0; i < localStorage.length; i++) {
          var k = localStorage.key(i); snapshot.local[k] = clip(localStorage.getItem(k));
        }
      } catch (e) { snapshot.localError = String(e); }
      try {
        for (var j = 0; j < sessionStorage.length; j++) {
          var s = sessionStorage.key(j); snapshot.session[s] = clip(sessionStorage.getItem(s));
        }
      } catch (e) { snapshot.sessionError = String(e); }
      return snapshot;
    }
  };
  ['log', 'info', 'warn', 'error', 'debug'].forEach(function (level) {
    var original = console[level] ? console[level].bind(console) : function () {};
    console[level] = function () {
      var parts = [];
      for (var i = 0; i < arguments.length; i++) { parts.push(typeof arguments[i] === 'string' ? arguments[i] : clip(arguments[i])); }
      send('console', { level: level, text: parts.join(' ') });
      original.apply(null, arguments);
    };
  });
  window.addEventListener('error', function (event) {
    send('error', { message: clip(event.message), source: event.filename, line: event.lineno, column: event.colno });
  });
  window.addEventListener('unhandledrejection', function (event) {
    send('error', { message: 'Unhandled rejection: ' + clip(event.reason) });
  });
  var captureBodies = window.__weblabCaptureBodies === true;
  window.__weblab.captureBodies = captureBodies;
  var bodyText = function (body) {
    if (body === undefined || body === null) { return undefined; }
    if (typeof body === 'string') { return clip(body); }
    if (typeof URLSearchParams !== 'undefined' && body instanceof URLSearchParams) { return clip(body.toString()); }
    return '[' + Object.prototype.toString.call(body).slice(8, -1) + ' body]';
  };
  var timing = function (start) { return Math.round(performance.now() - start); };
  var originalFetch = window.fetch;
  if (originalFetch) {
    window.fetch = function (input, init) {
      var url = typeof input === 'string' ? input : (input && input.url) || String(input);
      var method = (init && init.method) || (input && input.method) || 'GET';
      var start = performance.now();
      return originalFetch.call(window, input, init).then(function (response) {
        var entry = { kind: 'fetch', url: clip(String(url)), method: method, status: response.status, ms: timing(start) };
        if (!captureBodies) { send('network', entry); return response; }
        entry.requestBody = bodyText(init && init.body);
        var type = (response.headers && response.headers.get('content-type')) || '';
        if (!/text|json|xml|javascript|urlencoded/i.test(type) || /event-stream/i.test(type)) {
          send('network', entry);
          return response;
        }
        // Read a clone in the background so the page's own response is never delayed.
        response.clone().text().then(function (text) { entry.responseBody = clip(text); send('network', entry); },
          function () { send('network', entry); });
        return response;
      }, function (error) {
        send('network', { kind: 'fetch', url: clip(String(url)), method: method, error: clip(String(error)), ms: timing(start) });
        throw error;
      });
    };
  }
  var originalOpen = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (method, url) {
    this.__weblab = { method: String(method), url: clip(String(url)), start: performance.now() };
    return originalOpen.apply(this, arguments);
  };
  var reportXhr = function (failed) {
    if (!this.__weblab || this.__weblab.reported) { return; }
    this.__weblab.reported = true;
    var entry = {
      kind: 'xhr', url: this.__weblab.url, method: this.__weblab.method,
      status: failed ? 0 : this.status, ms: timing(this.__weblab.start), error: failed ? 'network error' : undefined
    };
    if (captureBodies) {
      entry.requestBody = this.__weblab.body;
      if (!failed && (this.responseType === '' || this.responseType === 'text')) { entry.responseBody = clip(this.responseText); }
    }
    send('network', entry);
  };
  var originalSend = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.send = function (body) {
    var request = this;
    if (request.__weblab) {
      if (captureBodies) { request.__weblab.body = bodyText(body); }
      // Listeners belong to each request: the prototype cannot take them.
      if (!request.__weblab.watched) {
        request.__weblab.watched = true;
        var meta = request.__weblab;
        request.addEventListener('load', function () { if (request.__weblab === meta) { reportXhr.call(request, false); } });
        request.addEventListener('error', function () { if (request.__weblab === meta) { reportXhr.call(request, true); } });
      }
    }
    return originalSend.apply(this, arguments);
  };
  send('injected', { href: String(location.href), readyState: document.readyState });
})();
"#;

/// The initialization script for one window.
pub fn bootstrap_script(capture_bodies: bool) -> String {
    format!("window.__weblabCaptureBodies = {capture_bodies};\n{BOOTSTRAP_JS}")
}

/// Clicks the element under a point given as fractions of the viewport. The event
/// is synthetic (`isTrusted` is false), so pages that insist on real input ignore it.
pub fn click_script(eval_id: &str, x: f64, y: f64) -> String {
    eval_wrapper(
        eval_id,
        &format!(
            "var el = document.elementFromPoint({x} * (window.innerWidth - 1), {y} * (window.innerHeight - 1)); \
             if (!el) {{ return {{ clicked: false }}; }} \
             if (el.focus) {{ el.focus(); }} el.click(); \
             return {{ clicked: true, tag: el.tagName, id: el.id || null }};"
        ),
    )
}

/// Wraps arbitrary code so the engine receives its result (or error) through the
/// bridge. Self-contained on purpose: it must work even when the bootstrap did not
/// run (for example on `about:blank`).
pub fn eval_wrapper(eval_id: &str, code: &str) -> String {
    format!(
        r#"(function () {{
  var send = function (type, payload) {{
    try {{
      var bridge = window.ipc || ((window.webkit || {{}}).messageHandlers || {{}}).ipc;
      if (bridge && bridge.postMessage) {{
        bridge.postMessage(JSON.stringify({{ type: type, payload: payload }}));
      }}
    }} catch (e) {{ }}
  }};
  Promise.resolve().then(function () {{
    try {{
      var result = (function () {{ {code} }})();
      var value;
      try {{ value = (typeof result === 'object' && result !== null) ? JSON.stringify(result) : String(result); }}
      catch (e) {{ value = String(result); }}
      if (typeof value === 'string' && value.length > 8192) {{ value = value.slice(0, 8192) + '…[truncated]'; }}
      send('eval-result', {{ evalId: '{eval_id}', ok: true, value: value }});
    }} catch (error) {{
      send('eval-result', {{ evalId: '{eval_id}', ok: false, error: String(error) }});
    }}
  }});
}})();"#
    )
}

/// Snapshots localStorage/sessionStorage through the bootstrap helper when present,
/// falling back to a plain read otherwise.
pub fn storage_reader(eval_id: &str) -> String {
    eval_wrapper(
        eval_id,
        r#"return window.__weblab ? window.__weblab.storage() : { error: 'bootstrap not present' };"#,
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn bootstrap_declares_bridge_and_capture_hooks() {
        assert!(BOOTSTRAP_JS.contains("window.ipc"));
        assert!(BOOTSTRAP_JS.contains("'console'"));
        assert!(BOOTSTRAP_JS.contains("unhandledrejection"));
        assert!(BOOTSTRAP_JS.contains("originalFetch"));
        assert!(BOOTSTRAP_JS.contains("XMLHttpRequest.prototype.open"));
        // Calling addEventListener on the prototype throws and ends the bootstrap.
        assert!(!BOOTSTRAP_JS.contains("XMLHttpRequest.prototype.addEventListener"));
        assert!(BOOTSTRAP_JS.contains("__weblab"));
        assert!(BOOTSTRAP_JS.contains("'injected'"));
    }

    #[test]
    fn body_capture_is_opt_in_per_window() {
        assert!(bootstrap_script(false).starts_with("window.__weblabCaptureBodies = false;"));
        assert!(bootstrap_script(true).starts_with("window.__weblabCaptureBodies = true;"));
        assert!(BOOTSTRAP_JS.contains("responseBody"));
        assert!(click_script("cl-1", 0.5, 0.25).contains("0.25 * (window.innerHeight - 1)"));
    }

    #[test]
    fn eval_wrapper_embeds_code_and_id() {
        let wrapped = eval_wrapper("ev-1", "return 6 * 7;");
        assert!(wrapped.contains("ev-1"));
        assert!(wrapped.contains("return 6 * 7;"));
        assert!(wrapped.contains("eval-result"));
        // The wrapper must be balanced JS: braces and parens.
        assert_eq!(wrapped.matches('{').count(), wrapped.matches('}').count());
        assert_eq!(wrapped.matches('(').count(), wrapped.matches(')').count());
    }

    #[test]
    fn storage_reader_wraps_code() {
        assert!(storage_reader("s-1").contains("__weblab.storage()"));
    }
}
