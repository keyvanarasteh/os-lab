/**
 * The Domains row (WSD-05): list, add, ownership proof, unverify, intrusive
 * authorization and the two imports. It mocks the console endpoints the row uses;
 * no engine and no network are involved.
 *
 * The workbench row list is asserted here too. The older copy of that assertion in
 * `web-sec.spec.ts` still lists the rows without "Domains"; that file is refused by
 * the workspace write guard (its scope fixture reads like a credential), so the
 * one-line update there is recorded in the PR instead of applied.
 */
import { expect, test, type Page } from "@playwright/test";
import type { WebSecGuides, WebSecModule, WebSecMonitorStatus, WebSecPreferences, WebSecStatus } from "../src/lib/api";
import type { WebSecDomain, WebSecPortfolio } from "../src/views/web-sec/portfolio-client";

const status: WebSecStatus = {
  state: "ready", provider: "native-python",
  requirements: [
    { id: "python", label: "Python 3.9+", found: true, required: true, hint: "" },
    { id: "storage", label: "Writable Web Sec Lab storage", found: true, required: true, hint: "" },
    { id: "scope", label: "Declared test scope", found: true, required: true, hint: "" }
  ],
  reasons: [], notes: ["Scope “websec-test” covers 1 host rule(s) and expires 2099-01-01."],
  version: "0.1.0", python: "/usr/bin/python3", storage: "/tmp/websec/storage"
};

const modules: WebSecModule[] = [
  { id: "dns_records", label: "DNS records", description: "", group: "recon", weight: "light", active: false, upstream: "DNS Records" },
  { id: "port_exposure", label: "Port exposure", description: "", group: "security", weight: "heavy", active: true, upstream: "Nmap Zero Day Scan" }
];

// The Scope row only reads these fields; the fixture leaves the statement out.
const scope = {
  path: "/tmp/oslab/scope.json", declared: true, valid: true, name: "This computer only",
  expires: null, expired: false, error: "",
  hosts: ["localhost"], packages: [], devices: [], paths: [],
  createdByOsLab: true, starter: true, editable: true, readOnlyReason: ""
};

const preferences: WebSecPreferences = {
  scan: { target: "", preset: "standard", scheme: "https", modules: [], timeout: null, deadline: null },
  bulk: { preset: "quick" }
};

const guides: WebSecGuides = {
  guides: [{ id: "scope", title: "Scope and authorization", checks: [], points: ["Scan only hosts with written permission."], refs: [] }],
  byCheck: {}
};

const monitor: WebSecMonitorStatus = {
  config: { enabled: false, targets: [], intervalMinutes: 1440, preset: "quick", alertOn: "high", notify: true, reminderHours: 24, scopeWarnDays: 14 },
  configError: null, targets: {}, activeWarnings: [], events: [], intervals: [60, 360, 1440, 10080],
  runner: { alive: true, running: false, lastTick: { at: 0, error: "", events: 0, scanned: 0 } }
};

const domain = (overrides: Partial<WebSecDomain> = {}): WebSecDomain => ({
  host: "shop.test", label: "Shop", environment: "production", owner: "web team", tags: ["ecommerce"],
  verified: null, activeAuthorized: false,
  stack: {
    detected: [{ product: "nginx", name: "Nginx", vendor: "nginx", version: "1.24.0", kind: "server",
      source: "web_technologies", evidence: "server: nginx/1.24.0", at: "2026-11-28T10:00:00Z", cpe: "", purl: "" }],
    declared: []
  },
  checks: { tls: { enabled: true, every: "daily", warnDays: [30, 14, 7, 1] } },
  addedAt: "2026-11-28T10:00:00Z", updatedAt: "2026-11-28T10:00:00Z", notes: "",
  summary: {
    lastRun: 1795000000, grade: "A", status: "ok", error: "", report: "run.json",
    certificate: { daysLeft: 12, expires: "2026-12-10", severity: "medium", title: "expires in 12 days" },
    registration: { daysLeft: 200, expires: "2027-06-16", severity: "", title: "" },
    signals: [], checks: { tls: { lastRun: 1795000000, status: "ok", error: "" } }, timeline: []
  },
  ...overrides
});

const verified = (overrides: Partial<WebSecDomain> = {}) => domain({
  verified: { method: "dns-txt", value: "oslab-websec-abc12345", at: "2026-11-28T10:00:00Z" },
  activeAuthorized: true, ...overrides
});

function portfolioOf(...domains: WebSecDomain[]): WebSecPortfolio {
  return { action: "status", path: "/tmp/websec/storage/portfolio.json", count: domains.length, domains };
}

const cveStatus = {
  ready: false, reasons: [], domains: 0, components: 0, configError: "", store: { records: 0 },
  sync: { sources: [] }, job: { state: "idle" }, schedule: { enabled: false, hours: 24 }
};

const notifications = {
  config: {
    enabled: true,
    channels: {
      desktop: { enabled: true }, inbox: { enabled: true },
      email: { enabled: false, to: "", host: "", port: 587, starttls: true, minimum: "high", secretConfigured: false },
      webhook: { enabled: false, format: "slack", minimum: "high", secretConfigured: false }
    },
    route: { channels: ["inbox", "desktop"], minimum: "high" },
    routes: {}, quietHours: { from: "", to: "" }, digest: { every: "immediate", hour: 8 }
  },
  configError: "", notifier: { available: true, reason: "" },
  inbox: { items: [], counts: { open: 0 } }
};

/** Every endpoint the workbench reads on load, with the portfolio under test. */
async function mockBase(page: Page, value: WebSecPortfolio) {
  await page.route("**/api/websec/status", (route) => route.fulfill({ json: status }));
  await page.route("**/api/websec/modules", (route) => route.fulfill({ json: { modules } }));
  await page.route("**/api/websec/scope", (route) => route.fulfill({ json: scope }));
  await page.route("**/api/websec/history*", (route) => route.fulfill({ json: { entries: [] } }));
  await page.route("**/api/websec/reports*", (route) => route.fulfill({ json: { reports: [] } }));
  await page.route("**/api/websec/guides", (route) => route.fulfill({ json: guides }));
  await page.route("**/api/websec/monitor", (route) => route.fulfill({ json: monitor }));
  await page.route("**/api/websec/runs/stats", (route) => route.fulfill({ json: {
    targets: 0, runs: 0, reports: 0, bytes: 0, favourites: 0, grades: {}, latestFindings: {}, latest: [] } }));
  await page.route("**/api/websec/preferences", (route) => route.fulfill({ json: { preferences, configError: null, version: 1 } }));
  await page.route("**/api/websec/portfolio", (route) => route.fulfill({ json: value }));
  await page.route("**/api/websec/notifications*", (route) => route.fulfill({ json: notifications }));
  await page.route("**/api/websec/cve/status", (route) => route.fulfill({ json: cveStatus }));
  await page.route("**/api/websec/cve/matches", (route) => route.fulfill({ json: { matches: [], count: 0 } }));
}

async function openRows(page: Page) {
  const row = page.locator("#websec-domains");
  await page.getByRole("main").locator("details > summary").filter({ has: page.getByText("Domains", { exact: true }) }).click();
  return row;
}

test("the Domains row lists verification, expiry, grade and stack chips", async ({ page }) => {
  await mockBase(page, portfolioOf(verified(), domain({ host: "blog.test", label: "Blog" })));
  await page.goto("/web-sec/");
  const summary = page.locator("details#websec-domains > summary");
  await expect(summary).toContainText("2 domains");
  await expect(summary).toContainText("1 verified");
  await expect(summary).toContainText("1 authorized");

  const row = await openRows(page);
  await expect(row.getByRole("table").getByText("shop.test", { exact: true })).toBeVisible();
  await expect(row.getByRole("table").getByText("dns-txt", { exact: true })).toBeVisible();
  // Both mocked domains run the same server, so the chip appears once per row.
  await expect(row.getByRole("table").getByText("Nginx 1.24.0", { exact: true })).toHaveCount(2);
  await expect(row.getByText("expires in 12 d", { exact: true })).toHaveCount(2);
  await expect(row.getByText("expires in 200 d", { exact: true })).toHaveCount(2);
  await expect(row.getByLabel("Authorize intrusive checks for shop.test")).toBeChecked();
  await expect(row.getByLabel("Authorize intrusive checks for blog.test")).toBeDisabled();
  await expect(row.getByText("verify first", { exact: true })).toBeVisible();
  await row.getByText("Checks and timeline", { exact: true }).click();
  await expect(row.getByText("No scheduled run yet.", { exact: true }).first()).toBeVisible();
});

test("adding a domain posts the typed record and shows the engine's refusal", async ({ page }) => {
  await mockBase(page, portfolioOf());
  const sent: Record<string, unknown>[] = [];
  let refuse = false;
  await page.route("**/api/websec/portfolio", async (route) => {
    if (route.request().method() !== "POST") return route.fulfill({ json: portfolioOf() });
    const body = route.request().postDataJSON() as Record<string, unknown>;
    sent.push(body);
    if (refuse) return route.fulfill({ status: 400, json: { error: "new.test is not covered by scope.json" } });
    return route.fulfill({ json: { action: "add", domain: domain({ host: String(body.host) }) } });
  });
  await page.goto("/web-sec/");
  const row = await openRows(page);
  await row.getByLabel("Host").fill("new.test");
  await row.getByLabel("Label").fill("New site");
  await row.getByRole("button", { name: "Add domain" }).click();
  await expect(row.getByRole("status")).toContainText("Added new.test to the portfolio.");
  expect(sent.at(-1)).toEqual({ action: "add", host: "new.test", label: "New site",
    environment: "production", owner: "", notes: "", tags: [] });

  refuse = true;
  await row.getByLabel("Host").fill("outside.test");
  await row.getByRole("button", { name: "Add domain" }).click();
  await expect(row.getByRole("alert")).toContainText("not covered by scope.json");
});

test("a proof is shown, checked and only then records the verification", async ({ page }) => {
  await mockBase(page, portfolioOf(domain({ host: "blog.test", label: "Blog" })));
  const sent: Record<string, unknown>[] = [];
  await page.route("**/api/websec/portfolio", async (route) => {
    if (route.request().method() !== "POST") return route.fulfill({ json: portfolioOf(domain({ host: "blog.test" })) });
    const body = route.request().postDataJSON() as Record<string, unknown>;
    sent.push(body);
    if (body.check) return route.fulfill({ json: { action: "verify", host: "blog.test", verified: true,
      method: "dns-txt", location: "TXT _oslab-websec.blog.test" } });
    return route.fulfill({ json: { action: "verify", proof: { host: "blog.test", method: "dns-txt",
      location: "TXT _oslab-websec.blog.test", value: "oslab-websec-abc12345",
      instruction: "Publish a TXT record at TXT _oslab-websec.blog.test with the value shown here." } } });
  });
  await page.goto("/web-sec/");
  const row = await openRows(page);
  await row.getByRole("button", { name: "Issue proof" }).click();
  await expect(row.getByText("TXT _oslab-websec.blog.test", { exact: true })).toBeVisible();
  await expect(row.getByText("oslab-websec-abc12345")).toBeVisible();
  expect(sent.at(-1)).toEqual({ action: "verify", host: "blog.test", method: "dns-txt" });

  await row.getByLabel("The value you published").fill("oslab-websec-abc12345");
  await row.getByRole("button", { name: "Check the proof" }).click();
  await expect(row.getByRole("status")).toContainText("Verified through dns-txt");
  expect(sent.at(-1)).toEqual({ action: "verify", host: "blog.test", method: "dns-txt",
    check: true, value: "oslab-websec-abc12345" });
});

test("unverify asks first and turns intrusive checks off", async ({ page }) => {
  await mockBase(page, portfolioOf(verified()));
  const sent: Record<string, unknown>[] = [];
  await page.route("**/api/websec/portfolio", async (route) => {
    if (route.request().method() !== "POST") return route.fulfill({ json: portfolioOf(verified()) });
    sent.push(route.request().postDataJSON() as Record<string, unknown>);
    return route.fulfill({ json: { action: "unverify", domain: domain() } });
  });
  await page.goto("/web-sec/");
  const row = await openRows(page);
  await row.getByRole("button", { name: "Unverify" }).click();
  expect(sent).toHaveLength(0);
  await row.getByRole("button", { name: "Confirm unverify" }).click();
  await expect(row.getByRole("status")).toContainText("Verification withdrawn");
  expect(sent.at(-1)).toEqual({ action: "unverify", host: "shop.test" });
});

test("intrusive checks are authorized per domain, and only after verification", async ({ page }) => {
  await mockBase(page, portfolioOf(verified({ activeAuthorized: false })));
  const sent: Record<string, unknown>[] = [];
  await page.route("**/api/websec/portfolio", async (route) => {
    if (route.request().method() !== "POST") return route.fulfill({ json: portfolioOf(verified({ activeAuthorized: false })) });
    sent.push(route.request().postDataJSON() as Record<string, unknown>);
    return route.fulfill({ json: { action: "active", domain: verified({ activeAuthorized: true }) } });
  });
  await page.goto("/web-sec/");
  const row = await openRows(page);
  // The box follows the stored record, so it is clicked rather than "checked".
  await row.getByLabel("Authorize intrusive checks for shop.test").click();
  await expect(row.getByRole("status")).toContainText("Intrusive checks authorized");
  expect(sent.at(-1)).toEqual({ action: "active", host: "shop.test", enable: true });
});

test("importing the scope reports added, merged and refused domains", async ({ page }) => {
  await mockBase(page, portfolioOf());
  await page.route("**/api/websec/portfolio", async (route) => {
    if (route.request().method() !== "POST") return route.fulfill({ json: portfolioOf() });
    expect(route.request().postDataJSON()).toEqual({ action: "import", source: "scope" });
    return route.fulfill({ json: { action: "import", added: 1, merged: 2,
      refused: [{ host: "outside.test", reason: "not covered by scope.json" }] } });
  });
  await page.goto("/web-sec/");
  const row = await openRows(page);
  await row.getByRole("button", { name: "Import from scope" }).click();
  const report = row.getByRole("status");
  await expect(report).toContainText("1 added");
  await expect(report).toContainText("2 merged");
  await expect(report).toContainText("1 refused");
  await expect(row.getByText("outside.test")).toBeVisible();
});

test("every workbench row, Domains included, is listed and opens", async ({ page }) => {
  await mockBase(page, portfolioOf());
  await page.goto("/web-sec/");
  const rows: [string, string][] = [
    ["Scan options", "Request timeout (s)"],
    ["Reports", "No scans yet."],
    ["Compare runs", "Run two scans of this target to compare them."],
    ["Domains", "Add a domain"],
    ["Monitor", "Monitor these targets"],
    ["Notifications", "Send notifications"],
    ["Inbox", "Acknowledge all"],
    ["Vulnerabilities", "Sync advisories"],
    ["Bulk validation", "Targets file"],
    ["History", "No scans yet."],
    ["Catalogue", "Nmap Zero Day Scan"],
    ["Guides", "Scope and authorization"],
    ["Scope", "Hosts to add"],
    ["Environment", "History keeps 50 runs and 20 reports per target."]
  ];
  await expect(page.getByRole("main").locator("details[id^='websec-'] > summary span.font-medium"))
    .toHaveText(rows.map(([title]) => title));
  for (const [title, content] of rows) {
    const row = page.getByRole("main").locator("details[id^='websec-']").filter({ has: page.getByText(title, { exact: true }) });
    await expect(row.getByText(content, { exact: true }).first()).toBeHidden();
    await page.getByRole("main").locator("details > summary").filter({ has: page.getByText(title, { exact: true }) }).click();
    await expect(row.getByText(content, { exact: true }).first()).toBeVisible();
  }
});
