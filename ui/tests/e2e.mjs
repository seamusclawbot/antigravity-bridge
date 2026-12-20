import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { createInterface } from "node:readline";
import { once } from "node:events";

const requireBrowser = process.argv.includes("--require-browser") || process.env.AGY_REQUIRE_BROWSER === "1";
const usePlaywrightBrowser = process.env.CHROME_EXECUTABLE_PATH === "playwright";
const candidates = process.env.CHROME_EXECUTABLE_PATH !== undefined ? [process.env.CHROME_EXECUTABLE_PATH] : [
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"
];
const executablePath = usePlaywrightBrowser ? undefined : candidates.find(p => p && fs.existsSync(p));
if (!usePlaywrightBrowser && !executablePath) {
  if (requireBrowser) {
    console.error("FAIL AT-1 through AT-7 — Chrome or Chromium required. Set CHROME_EXECUTABLE_PATH.");
    process.exit(1);
  }
  console.log("SKIP AT-1 through AT-7 — Chrome or Chromium missing. Set CHROME_EXECUTABLE_PATH.");
  process.exit(0);
}

const tee = "Qwen/Qwen3.8-27B", second = "deepseek-ai/DeepSeek-V4.1-Flash-1017";
const cloud = "openai/gpt-6.3-astra", codex = "codex:gpt-6.3-astra";
process.env.TMPDIR = path.resolve("tests");
const root = fs.mkdtempSync(path.join(os.tmpdir(), ".mcp-"));
process.env.TMPDIR = root;
const cache = path.join(root, "cache/nearai-agy");
const state = path.join(root, "config/nearai-agy/ui_state.json");
function seed() {
  fs.mkdirSync(cache, { recursive: true });
  const timestamp = Date.now() / 1000;
  const models = [tee, second].map(id => ({ id, provider_type: "vllm", attestable: true,
    attestation_supported: true, verifiable: true, provider: "vllm" }));
  models.push({ id: cloud, provider_type: "openai", provider: "openai", attestable: false });
  fs.writeFileSync(path.join(cache, "models.json"), JSON.stringify({ schema_version: 2,
    gateway: "https://cloud-api.near.ai/v1", fetched_at: timestamp, models, privacy_complete: true }));
  const ledger = [
    { peer: "local", model: "local:lan", cost_usd: 0, estimated_savings_usd: 0.05 },
    { peer: "nearai", model: tee, cost_usd: 2, estimated_savings_usd: 0 }
  ];
  fs.writeFileSync(path.join(cache, "usage_ledger.jsonl"), ledger.map(row =>
    JSON.stringify({ timestamp, prompt_tokens: 10, completion_tokens: 5, ...row }) + "\n").join(""));
}

let child, browser, server;
function startMcp() {
  const python = process.env.AGY_PYTHON || "../.venv/bin/python";
  child = spawn(fs.existsSync(python) || !python.includes("/") ? python : "python3",
    ["-m", "agy_bridge.cli.main", "mcp-serve", "--enable-ui"], {
      env: { PATH: process.env.PATH, PYTHONPATH: path.resolve("../src"), HOME: root,
        XDG_CONFIG_HOME: path.join(root, "config"), XDG_CACHE_HOME: path.join(root, "cache"),
        TMPDIR: root, PYTHONUNBUFFERED: "1", PYTHONUTF8: "1" },
      stdio: ["pipe", "pipe", "ignore"]
    });
  let id = 0;
  const pending = new Map();
  const fail = () => { for (const finish of pending.values()) finish(null); };
  child.on("error", fail).on("exit", fail);
  child.stdin.on("error", fail);
  createInterface({ input: child.stdout }).on("line", line => {
    try {
      const msg = JSON.parse(line);
      pending.get(msg.id)?.(msg);
    } catch { fail(); }
  });
  return (method, params = {}) => new Promise((resolve, reject) => {
    const key = ++id;
    const timer = setTimeout(() => finish(null), 15000);
    function finish(msg) {
      clearTimeout(timer);
      pending.delete(key);
      if (msg?.result) resolve(msg.result);
      else reject(Error("MCP failed or timed out: " + method));
    }
    pending.set(key, finish);
    child.stdin.write(JSON.stringify({ jsonrpc: "2.0", id: key, method, params }) + "\n");
  });
}

// Runs in the parent. Only the opaque app frame can send requests.
function host() {
  let frame = document.querySelector("#app"), mode = "aux_pane", messages = 0;
  const calls = [], attached = [];
  const send = packet => frame.contentWindow.postMessage({ jsonrpc: "2.0", ...packet }, "*");
  const notify = (name, params) => send({ method: "ui/notifications/" + name, params });
  async function call(params) {
    calls.push(params.name);
    return window.callMcp(params);
  }
  window.__host = {
    sendTheme: theme => notify("host-context-changed", { theme }),
    getAttached: () => attached.at(-1),
    getUpdates: () => attached,
    getMessageCount: () => messages,
    getToolCalls: () => calls,
    reloadApp(next) {
      mode = next;
      const fresh = frame.cloneNode();
      frame.replaceWith(fresh);
      frame = fresh;
    }
  };
  window.addEventListener("message", async e => {
    if (e.source !== frame.contentWindow || e.origin !== "null" || e.data?.jsonrpc !== "2.0") return;
    const { id, method, params } = e.data;
    const reply = result => send({ id, result });
    switch (method) {
      case "ui/initialize":
        return reply({ protocolVersion: params.protocolVersion, hostInfo: { name: "Regression", version: "1" },
          hostCapabilities: mode === "aux_pane" ? { serverTools: {}, updateModelContext: {} } : { serverTools: {} },
          hostContext: { theme: "dark", styles: { variables: { "--font-sans": "system-ui" } } } });
      case "ui/notifications/initialized":
        notify("tool-input", { arguments: {} });
        return notify("tool-result", await call({ name: "open_agy_bridge_assistant", arguments: {} }));
      case "tools/call": return reply(await call(params));
      case "ui/update-model-context": attached.push(params); return reply({});
      case "ui/message": messages++; return reply({});
      default:
        if (id !== undefined) send({ id, error: { code: -32601, message: "Unsupported method" } });
    }
  });
}

const errors = [], results = Array(7).fill("SKIP");
let current = 0;
try {
  seed();
  const rpc = startMcp();
  await rpc("initialize", { protocolVersion: "2025-06-18", capabilities: {},
    clientInfo: { name: "Regression", version: "1" } });
  child.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n');
  const resource = await rpc("resources/read", { uri: "ui://agy-bridge/assistant.html" });
  const html = resource.contents[0].text;
  assert.ok(html.includes("Content-Security-Policy"));
  const team = (await rpc("tools/call", { name: "ui_team_state", arguments: {} })).structuredContent;
  for (const id of [tee, second, cloud]) assert.equal(team.models.find(m => m.id === id)?.tee_eligible, id !== cloud);
  const parent = '<!doctype html><style>body{margin:0}iframe{display:block;width:100%;height:100vh;border:0}</style>' +
    '<iframe id="app" src="/assistant" sandbox="allow-scripts"></iframe><script>(' + host + ')()</script>';
  server = http.createServer((req, res) => {
    if (!["/", "/assistant"].includes(req.url)) return res.writeHead(204).end();
    res.writeHead(200, { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" });
    res.end(req.url === "/" ? parent : html);
  });
  const { chromium } = await import("playwright-core");
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  browser = await chromium.launch({
    ...(usePlaywrightBrowser ? {} : { executablePath }),
    headless: true,
    chromiumSandbox: process.platform !== "linux",
    args: process.platform === "linux" ? ["--disable-dev-shm-usage"] : [],
    env: {
      HOME: root, PATH: process.env.PATH, TMPDIR: root, XDG_CONFIG_HOME: root, XDG_CACHE_HOME: root
    }
  });
  const page = await browser.newPage({ viewport: { width: 360, height: 760 } });
  page.setDefaultTimeout(8000);
  page.on("console", msg => { if (msg.type() === "error") errors.push("console error"); });
  page.on("pageerror", () => errors.push("page error"));
  await page.exposeFunction("recordViolation", directive => errors.push("CSP " + directive));
  await page.addInitScript(() => document.addEventListener("securitypolicyviolation",
    event => window.recordViolation(event.effectiveDirective)));
  await page.exposeFunction("callMcp", async params => {
    let structuredContent;
    if (params.name === "ui_quota_refresh") {
      structuredContent = { captured_at_utc: "2026-01-01T00:00:00Z", colab: {}, grok: {},
        antigravity: { status: "ok", groups: [{ name: "Test", buckets: [
          { remaining_fraction: null }, { remaining_fraction: 0.75 }
        ] }] } };
    } else if (params.name === "ui_attestation_check") {
      structuredContent = { ok: false, verify_crypto: false,
        verification_summary: { gateway_quote: "valid", model_execution: "unchecked" } };
    } else {
      assert.ok(["open_agy_bridge_assistant", "ui_team_state", "ui_team_validate", "ui_team_save",
        "ui_usage_summary", "ui_readiness"].includes(params.name));
      return rpc("tools/call", params);
    }
    return { content: [], structuredContent };
  });

  const frame = page.frameLocator("#app");
  const find = selector => frame.locator(selector);
  const click = async id => {
    const control = find("#" + id);
    // Settle scrolling inside the sandboxed frame before Playwright sends pointer input.
    await control.evaluate(async button => {
      button.scrollIntoView({ block: "center", behavior: "instant" });
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      const { x, y, width, height } = button.getBoundingClientRect();
      const hit = document.elementFromPoint(x + width / 2, y + height / 2);
      if (!button.contains(hit)) throw Error("Button center is obscured: " + button.id);
      if (button.disabled) throw Error("Button is disabled: " + button.id);
      // Dispatch DOM click after hit-testing because Chromium/Playwright mis-maps
      // CDP pointer coordinates for scrolled opaque-origin (sandbox="allow-scripts") iframes.
      button.click();
    });
  };
  const row = id => find(".model").filter({ hasText: id });
  const box = id => row(id).locator("input");
  const visible = (selector, hasText) => find(selector).filter({ hasText }).first().waitFor();
  const calls = () => page.evaluate(() => window.__host.getToolCalls());
  const updates = () => page.evaluate(() => window.__host.getUpdates());
  const reload = async mode => {
    await page.evaluate(m => window.__host.reloadApp(m), mode);
    await find("#team").waitFor();
  };
  async function check(number, test) {
    current = number;
    await test();
    assert.ok(await find("html").evaluate(el => el.scrollWidth <= el.clientWidth), "Horizontal overflow");
    assert.equal(await page.evaluate(() => window.__host.getMessageCount()), 0);
    assert.ok(!(await find("#error").textContent()), "App reported an error");
    assert.ok(!/bearer\s|sk-[\w-]{8}|authorization:|api[_-]?key[:=]|\.mcp-/i.test(await find("body").innerText()),
      "Sensitive data in app");
    assert.deepEqual(errors, []);
    results[number - 1] = "PASS";
  }

  await check(1, async () => {
    await page.goto("http://127.0.0.1:" + server.address().port);
    await find("#team").waitFor();
    assert.deepEqual(await find('[role="tab"]').allTextContents(), ["Team", "Usage", "Checks"]);
    const background = () => find("html").evaluate(el => getComputedStyle(el).backgroundColor);
    await find('html[data-theme="dark"]').waitFor();
    const dark = await background();
    await page.evaluate(() => window.__host.sendTheme("light"));
    await find('html[data-theme="light"]').waitFor();
    assert.notEqual(await background(), dark);
  });
  await check(2, async () => {
    await visible("#description", /skills and subagents/);
    const pill = find("#sources button").filter({ hasText: "Codex · Not configured" });
    await pill.click();
    assert.equal(await pill.getAttribute("aria-pressed"), "true");
    assert.equal(await find(".model").count(), 1);
    await pill.click();
    for (const [id, label] of [[tee, "NEAR AI · TEE-hosted"], [cloud, "NEAR AI · Cloud proxy"],
      [codex, "Codex · Subscription"], ["local:self-hosted", "Local / Self-hosted"]]) {
      assert.ok((await row(id).textContent()).includes(label));
    }
    assert.match(await row(codex).textContent(), /Auth needed.*Swarm only/);
    for (const query of [tee, "openai-codex", "Subscription", "nearai"]) {
      await find("#search").fill(query);
      assert.equal(await row(query === tee || query === "nearai" ? tee : codex).count(), 1);
    }
    await find("#mode").selectOption("council");
    await visible("#description", /2–4.*concurrent adversarial review/);
    await find("#preset").selectOption("custom");
    await box(tee).check();
    await box(codex).check();
    await click("attach");
    await visible("#feedback", /not directly callable/);
    assert.ok((await calls()).includes("ui_team_validate"));
    await box(codex).uncheck();
    await box(cloud).check();
    await find("#tee").check();
    await click("attach");
    await visible("#feedback", /TEE-only/i);
    assert.equal((await updates()).length, 0);
  });
  await check(3, async () => {
    await find("#mode").selectOption("swarm");
    await box(tee).check();
    await find("#budget").fill("3");
    await click("save");
    await visible("#feedback", "Default saved");
    const saved = JSON.parse(fs.readFileSync(state, "utf8"));
    assert.equal(saved.revision, 1);
    assert.deepEqual(saved.defaults.council, team.defaults.council);
    await reload("aux_pane");
    assert.ok(await box(tee).isChecked());
    assert.equal(await find("#budget").inputValue(), "3");
  });
  await check(4, async () => {
    await click("attach");
    await find("#attached").waitFor();
    const history = await updates();
    assert.equal(history.length, 1);
    const [item] = history[0].content;
    assert.equal(item.type, "text");
    assert.match(item._meta["com.google.antigravity/ui"].label, /Swarm.*1 model/);
    assert.deepEqual(JSON.parse(item.text), { ...team.defaults.swarm, mode: "swarm", panel: [tee], budget_target_usd: 3 });
    assert.ok(await find("#drift").isHidden());
    await find("#budget").fill("4");
    await find("#drift").waitFor();
    await click("detach");
    await find("#attached").waitFor({ state: "hidden" });
    assert.deepEqual((await updates())[1].content, []);
    await find("#budget").fill("3");
  });
  await check(5, async () => {
    await click("t-usage");
    const totals = async () => {
      await visible(".card .line", /^Calls2$/);
      await visible(".card .line", /^NEAR AI spend\$2\.00$/);
      await visible(".card .line", /Remaining.*\$1\.00/);
    };
    await visible("#summary td", "Local / Self-hosted ($0)");
    await visible("#summary small", "Provider quota");
    await totals();
    await find("#group").selectOption("model");
    await visible("#summary td", tee);
    await totals();
    assert.ok(!(await calls()).includes("ui_quota_refresh"));
    await click("refresh");
    await visible("#quota", /Unavailable.*75% left/);
    assert.doesNotMatch(await find("#quota").textContent(), /\b0%/);
  });
  await check(6, async () => {
    await click("t-checks");
    await click("recheck");
    await find("#recheck:not([aria-busy])").waitFor();
    assert.ok((await calls()).includes("ui_readiness"));
    await visible("#policy", /TEE-hosted.*1 \/ 1 eligible/);
    await visible("#evidence", "Attestation: Unchecked");
    assert.ok(!(await calls()).includes("ui_attestation_check"));
    await visible("#attest-scope", /gateway\/default.*does not verify every selected model individually/);
    await click("verify");
    await visible("#evidence", /Failed.*Model executionunchecked/);
    await visible("#evidence", /gateway\/default preflight .*not per-model verification/);
    assert.doesNotMatch(await find("#evidence").textContent(), /Verified/);
  });
  await check(7, async () => {
    await reload("global_view");
    assert.ok(await find("#attach").isDisabled());
    await find("#hint").waitFor();
    assert.equal((await updates()).length, 2);
    assert.equal(fs.readFileSync(path.join(cache, "usage_ledger.jsonl"), "utf8").trim().split("\n").length, 2);
  });
} catch (error) {
  if (current) results[current - 1] = "FAIL";
  if (error.code === "ERR_MODULE_NOT_FOUND") console.error("Missing playwright-core in ui/node_modules");
  const summary = (error.message ?? "").replaceAll(root, "<tmp>").split("\n").slice(0, 20).join("\n");
  console.error(current ? "AT-" + current : "Setup", error.code ?? error.name,
    error.stack?.split("\n").find(line => line.includes("e2e.mjs:"))?.trim() ?? "", summary, errors);
  process.exitCode = 1;
} finally {
  console.table(results.map((status, i) => ({ test: "AT-" + (i + 1), status })));
  await browser?.close().catch(() => {});
  server?.close();
  server?.closeAllConnections();
  if (child?.pid && child.exitCode === null && child.signalCode === null) {
    const closed = once(child, "close");
    child.kill();
    await closed;
  }
  fs.rmSync(root, { recursive: true, force: true });
}
