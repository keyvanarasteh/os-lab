import assert from "node:assert/strict";
import { test } from "node:test";
import { allowed, missingRequired, REQUIRED, select, stageTargetEngine } from "./stage-runtime.mjs";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

test("secrets and local state never ship, even when tracked", () => {
  for (const p of ["android-lab/lab/.env", "ios-lab/mac/config.env", "x/notes.local.md", "a/b/key.pem", "win-lab/storage/disk.img", "linux-lab/id_rsa", ".private/x"]) {
    assert.equal(allowed(p), false, p);
  }
  for (const p of ["android-lab/lab/.env.example", "ios-lab/mac/config.env.example", "console/oslab.py"]) {
    assert.equal(allowed(p), true, p);
  }
});

test("only the runtime roots are selected", () => {
  const got = select([
    "labctl", "console/oslab.py", "dashboard/src/x.ts", "README.md", "firewall-lab/catalog.json",
    "docs/legal/PRIVACY.md", "android-lab/lab/.env", "app/package.json", "labctl-other",
    "plugins/cursor/os-lab/launcher.py", "scripts/cursor-plugin.py", "scripts/analysis/dropper_lab/x.py",
    ".agents/plugins/marketplace.json", ".claude-plugin/marketplace.json", ".grok-plugin/marketplace.json",
  ]);
  assert.deepEqual(got, [
    "labctl", "console/oslab.py", "firewall-lab/catalog.json", "docs/legal/PRIVACY.md",
    "plugins/cursor/os-lab/launcher.py", "scripts/cursor-plugin.py",
    ".agents/plugins/marketplace.json", ".claude-plugin/marketplace.json", ".grok-plugin/marketplace.json",
  ]);
});

test("MCP host plugin launchers and install helpers ship with the desktop runtime", () => {
  for (const path of [
    "plugins/claude/os-lab/launcher.py",
    "plugins/codex/os-lab/launcher.py",
    "plugins/cursor/os-lab/launcher.py",
    "plugins/zcode/os-lab/launcher.py",
    "plugins/grok/os-lab/launcher.py",
    "scripts/cursor-plugin.py",
    ".agents/plugins/marketplace.json",
  ]) {
    assert.ok(REQUIRED.includes(path), path);
    assert.deepEqual(select([path]), [path]);
  }
});

test("the bundle includes every console and lab entry point", () => {
  assert.deepEqual(missingRequired(REQUIRED), []);
  assert.deepEqual(missingRequired(REQUIRED.filter((p) => p !== "labctl")), ["labctl"]);
});

test("launcher grants each Tauri command it calls", () => {
  const base = join(import.meta.dirname, "..");
  const launcher = readFileSync(join(base, "ui", "launcher.js"), "utf8");
  const capability = JSON.parse(readFileSync(join(base, "src-tauri", "capabilities", "launcher.json"), "utf8"));
  const manifest = readFileSync(join(base, "src-tauri", "build.rs"), "utf8");
  const declared = readFileSync(join(base, "src-tauri", "permissions", "app_updates.toml"), "utf8");
  const commands = [...launcher.matchAll(/invoke\("([a-z_]+)"/g)].map((match) => match[1]);
  for (const command of commands) {
    assert.ok(capability.permissions.includes(`allow-${command.replaceAll("_", "-")}`), command);
    assert.ok(manifest.includes(`"${command}"`) || declared.includes(`"${command}"`), command);
  }
});

test("the container warning has an explicit, persistent opt-out", () => {
  const base = join(import.meta.dirname, "..");
  const html = readFileSync(join(base, "ui", "index.html"), "utf8");
  const launcher = readFileSync(join(base, "ui", "launcher.js"), "utf8");
  assert.match(html, /id="dont-show-row"[^>]*hidden/);
  assert.match(launcher, /container_warning_hidden/);
  assert.match(launcher, /container_warning_set_hidden/);
});

test("Source Lab ships with its core and private state is excluded", () => {
  const selected = select(["source-lab/run.py", "source-lab/list_inputs.py", "source-lab/engine/source_lab/paths.py", "source-lab/engine/source_lab/collectors/browser/canary.js", "source-lab/storage/control/session-hmac.key", "source-lab/resources/private.csv", "source-lab/legacy/snapshot.json", "source-lab/targets/third-party.apk"]);
  assert.deepEqual(selected, ["source-lab/run.py", "source-lab/list_inputs.py", "source-lab/engine/source_lab/paths.py", "source-lab/engine/source_lab/collectors/browser/canary.js"]);
  for (const path of ["source-lab/run.py", "source-lab/list_inputs.py", "console/source_api.py", "console/source_manifest_specs.json"]) assert.ok(REQUIRED.includes(path), path);
});

test("Cleanup Lab engine and catalog ship with the desktop runtime", () => {
  const selected = select([
    "cleanup-lab/engine/cleanup_lab/__init__.py",
    "cleanup-lab/engine/cleanup_lab/cli.py",
    "cleanup-lab/catalog/system.json",
    "cleanup-lab/storage/history.sqlite3",
    "cleanup-lab/.private/history.key",
  ]);
  assert.deepEqual(selected, [
    "cleanup-lab/engine/cleanup_lab/__init__.py",
    "cleanup-lab/engine/cleanup_lab/cli.py",
    "cleanup-lab/catalog/system.json",
  ]);
  for (const path of selected) assert.ok(REQUIRED.includes(path), path);
});

test("Web Lab engine manifest and entry points ship with the desktop runtime", () => {
  const selected = select([
    "web-lab/Makefile",
    "web-lab/browser/Cargo.toml",
    "web-lab/browser/src/main.rs",
    "web-lab/storage/engine.log",
    "web-lab/storage/engine.pid",
  ]);
  assert.deepEqual(selected, [
    "web-lab/Makefile",
    "web-lab/browser/Cargo.toml",
    "web-lab/browser/src/main.rs",
  ]);
  for (const path of selected) assert.ok(REQUIRED.includes(path), path);
});

test("a universal Mac engine is built for both processors and merged", () => {
  const out = mkdtempSync(join(tmpdir(), "stage-engine-"));
  const calls = [];
  try {
    stageTargetEngine(out, "universal-apple-darwin", (program, args) => calls.push([program, ...args]));
  } finally {
    rmSync(out, { recursive: true, force: true });
  }
  assert.deepEqual(calls.slice(0, 2).map((call) => call.at(-1)), ["aarch64-apple-darwin", "x86_64-apple-darwin"]);
  assert.equal(calls[2][0], "lipo");
  assert.equal(calls[2].filter((part) => part.endsWith(join("release", "weblab"))).length, 3);
  assert.deepEqual(calls[3].slice(-3), ["-verify_arch", "arm64", "x86_64"]);
});

test("a failed engine build stops a targeted release", () => {
  const out = mkdtempSync(join(tmpdir(), "stage-engine-"));
  try {
    assert.throws(() => stageTargetEngine(out, "universal-apple-darwin", () => { throw new Error("no toolchain"); }), /no toolchain/);
  } finally {
    rmSync(out, { recursive: true, force: true });
  }
});

test("both macOS release paths ask for the universal engine", () => {
  const app = join(import.meta.dirname, "..");
  assert.match(readFileSync(join(app, "scripts", "release-mac.sh"), "utf8"), /stage-runtime\.mjs --engine-target "\$TARGET"/);
  const workflow = readFileSync(join(app, "..", ".github", "workflows", "release-mac.yml"), "utf8");
  assert.match(workflow, /stage-runtime\.mjs --engine-target universal-apple-darwin/);
});
