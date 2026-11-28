import assert from "node:assert/strict";
import { test } from "node:test";
import { allowed, INCLUDE, missingRequired, REQUIRED, select, stageTargetEngine } from "./stage-runtime.mjs";
import { copyFileSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, statSync } from "node:fs";
import { execFileSync, spawnSync } from "node:child_process";
import { dirname, join } from "node:path";
import { tmpdir } from "node:os";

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

// The console decides which labs a host can run; the bundle decides which labs are installed.
// A lab in one list and not the other ships broken: Web Sec Lab did, and the sidebar read N/A.
test("every lab folder in the console ships in the desktop bundle", () => {
  const repo = join(import.meta.dirname, "..", "..");
  const source = readFileSync(join(repo, "console", "oslab.py"), "utf8");
  const start = source.indexOf("LABS = {");
  assert.ok(start > 0, "console/oslab.py declares LABS");
  const block = source.slice(start, source.indexOf("\n}\n", start));
  const dirs = [...block.matchAll(/"dir":\s*"([^"]+)"/g)].map((match) => match[1]);
  assert.ok(dirs.length >= 9, `parsed lab folders: ${dirs.join(", ")}`);
  const missing = dirs.filter((dir) => !INCLUDE.some((root) => dir === root || dir.startsWith(`${root}/`)));
  assert.deepEqual(missing, [], "a lab folder in console/oslab.py is missing from INCLUDE");
  for (const path of ["web-sec/run.py", "web-sec/engine/websec/cli.py", "web-sec/engine/websec/scope.py"]) {
    assert.ok(REQUIRED.includes(path), path);
    assert.deepEqual(select([path]), [path]);
  }
});

// README documents `./labctl …`; the stage script keeps the mode, so the tracked mode must stay +x.
test("the staged labctl stays executable", () => {
  const repo = join(import.meta.dirname, "..", "..");
  const root = mkdtempSync(join(tmpdir(), "stage-labctl-"));
  try {
    assert.deepEqual(stageTracked(repo, root, ["labctl"]), ["labctl"]);
    assert.notStrictEqual(statSync(join(root, "labctl")).mode & 0o111, 0,
      "./labctl must stay executable in the staged runtime");
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("Firewall Lab advisor files ship with the desktop runtime", () => {
  const selected = select(["firewall-lab/catalog.json", "firewall-lab/normalize.json", "firewall-lab/storage/scan.sqlite3"]);
  assert.deepEqual(selected, ["firewall-lab/catalog.json", "firewall-lab/normalize.json"]);
  for (const path of selected) {
    assert.ok(REQUIRED.includes(path), path);
    assert.deepEqual(select([path]), [path]);
  }
});

const PYTHON = process.env.OSLAB_PYTHON || process.env.PYTHON || (process.platform === "win32" ? "py" : "python3");
const PYTHON_ARGS = process.platform === "win32" && /^py(?:\.exe)?$/i.test(PYTHON) ? ["-3"] : [];

/** Copy the tracked files of `roots` into `dest` with the bundle's own filter. */
function stageTracked(repo, dest, roots) {
  const listed = execFileSync("git", ["-C", repo, "ls-files", "-z", "--", ...roots], { maxBuffer: 64 * 1024 * 1024 })
    .toString("utf8").split("\0").filter(Boolean);
  const files = select(listed);
  for (const rel of files) {
    const to = join(dest, rel);
    mkdirSync(dirname(to), { recursive: true });
    copyFileSync(join(repo, rel), to);
  }
  return files;
}

// A file list can be complete while the engine still cannot import or find console/scope_guard.py.
test("a staged copy of web-sec reports its own readiness", () => {
  const repo = join(import.meta.dirname, "..", "..");
  const root = mkdtempSync(join(tmpdir(), "oslab-stage-"));
  try {
    const files = stageTracked(repo, root, ["web-sec", "console/scope_guard.py"]);
    assert.ok(files.length > 60, `staged files: ${files.length}`);
    assert.ok(!files.some((path) => path.includes("/storage/")), "private storage never ships");
    assert.ok(files.includes("console/scope_guard.py"), "the engine loads the repository scope guard");
    const env = { ...process.env, PYTHONDONTWRITEBYTECODE: "1" };
    delete env.OSLAB_SCOPE_FILE;
    delete env.WEBSEC_STORAGE;
    delete env.WEBSEC_PYTHON;
    delete env.PYTHONPATH;
    const status = spawnSync(PYTHON, [...PYTHON_ARGS, join(root, "web-sec", "run.py"), "status", "--json"],
      { cwd: root, env, encoding: "utf8", timeout: 120_000 });
    assert.equal(status.status, 0, status.stderr);
    const payload = JSON.parse(status.stdout);
    assert.equal(typeof payload.version, "string");
    assert.ok(payload.modules >= 28, `modules: ${payload.modules}`);
    // A fresh data folder has no scope: the guard must still be found and say so.
    assert.equal(payload.scope.valid, false);
    assert.match(payload.scope.error, /scope\.json/);
    assert.equal(realpathSync(dirname(payload.scope.source)), realpathSync(root),
      `guard read ${payload.scope.source}, not the staged copy`);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
