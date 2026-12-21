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
    console.error("FAIL screenshots — Chrome or Chromium required. Set CHROME_EXECUTABLE_PATH.");
    process.exit(1);
  }
  console.log("SKIP screenshots — Chrome or Chromium missing. Set CHROME_EXECUTABLE_PATH.");
  process.exit(0);
}

const tee = "Qwen/Qwen3.8-27B", second = "deepseek-ai/DeepSeek-V4.1-Flash-1017";
const output = path.resolve("../docs/assets/assistant");
const root = fs.mkdtempSync(path.join(os.tmpdir(), ".mcp-"));
process.env.TMPDIR = root;
const cache = path.join(root, "cache/nearai-agy");
function seed() {
  fs.mkdirSync(cache, { recursive: true });
  const timestamp = Date.now() / 1000;
  const models = [tee, second].map(id => ({ id, provider_type: "vllm", attestable: true,
    attestation_supported: true, verifiable: true, provider: "vllm" }));
  for (const id of ["openai/gpt-6.3-astra", "anthropic/claude-sonnet-5-5"]) {
    const provider = id.split("/")[0];
    models.push({ id, provider, provider_type: provider, attestable: false });
  }
  fs.writeFileSync(path.join(cache, "models.json"), JSON.stringify({ schema_version: 2,
    gateway: "https://cloud-api.near.ai/v1", fetched_at: timestamp, models, privacy_complete: true }));
  const ledger = [
    { peer: "local", model: "local:lan", cost_usd: 0, estimated_savings_usd: 0.42 },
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
  const frame = document.querySelector("#app");
  const theme = location.pathname === "/app" ? "dark" : "light";
  document.documentElement.style.colorScheme = theme;
  document.querySelector("header span").textContent =
    (theme === "dark" ? "Antigravity Desktop App" : "Antigravity IDE") + " · Aux Pane";
  let messages = 0;
  const send = packet => frame.contentWindow.postMessage({ jsonrpc: "2.0", ...packet }, "*");
  const notify = (name, params) => send({ method: "ui/notifications/" + name, params });
  window.__host = { getMessageCount: () => messages };
  window.addEventListener("message", async e => {
    if (e.source !== frame.contentWindow || e.origin !== "null" || e.data?.jsonrpc !== "2.0") return;
    const { id, method, params } = e.data;
    const reply = result => send({ id, result });
    switch (method) {
      case "ui/initialize":
        return reply({ protocolVersion: params.protocolVersion, hostInfo: { name: "Screenshots", version: "1" },
          hostCapabilities: { serverTools: {}, updateModelContext: {} },
          hostContext: { theme, styles: { variables: { "--font-sans": "system-ui" } } } });
      case "ui/notifications/initialized":
        notify("tool-input", { arguments: {} });
        return notify("tool-result", await window.callMcp({ name: "open_agy_bridge_assistant", arguments: {} }));
      case "tools/call": return reply(await window.callMcp(params));
      case "ui/update-model-context": document.querySelector("b").hidden = !params.content.length;
        return reply({});
      case "ui/message": messages++; return reply({});
      default:
        if (id !== undefined) send({ id, error: { code: -32601, message: "Unsupported method" } });
    }
  });
}

const errors = [];
try {
  fs.mkdirSync(output, { recursive: true });
  seed();
  const rpc = startMcp();
  await rpc("initialize", { protocolVersion: "2025-06-18", capabilities: {},
    clientInfo: { name: "Screenshots", version: "1" } });
  child.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n');
  const resource = await rpc("resources/read", { uri: "ui://agy-bridge/assistant.html" });
  const html = resource.contents[0].text;
  assert.ok(html.includes("Content-Security-Policy"));
  const parent = `<!doctype html><meta charset="utf-8"><style>
    body { margin:0; padding:6px; background:light-dark(#edf1f6,#101216); font:600 12px system-ui }
    main { border:1px solid light-dark(#dce1e7,#393e47); border-radius:10px; overflow:hidden }
    header { height:36px; padding:0 14px; display:flex; justify-content:space-between; align-items:center;
      color:light-dark(#455367,#d2dae5); background:light-dark(#f8fafc,#22262c) }
    b { padding:2px 8px; border-radius:12px; background:#183658; color:#a6cbff; font-size:11px }
    iframe { display:block; width:100%; height:calc(100vh - 50px); border:0 }
  </style><main><header><span></span><b hidden>Attached</b></header>
  <iframe id="app" sandbox="allow-scripts"></iframe></main><script>(${host})();
  document.querySelector("#app").src="/assistant"</script>`;
  server = http.createServer((req, res) => {
    if (!["/app", "/ide", "/assistant"].includes(req.url)) return res.writeHead(204).end();
    res.writeHead(200, { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" });
    res.end(req.url === "/assistant" ? html : parent);
  });
  const { chromium } = await import("playwright-core");
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  browser = await chromium.launch({
    ...(usePlaywrightBrowser ? {} : { executablePath }),
    headless: true,
    chromiumSandbox: process.platform !== "linux",
    args: process.platform === "linux" ? ["--disable-dev-shm-usage"] : ["--force-device-scale-factor=2"],
    env: {
      HOME: root, PATH: process.env.PATH, TMPDIR: root, XDG_CONFIG_HOME: root, XDG_CACHE_HOME: root
    }
  });
  const page = await browser.newPage({ viewport: { width: 440, height: 1040 }, deviceScaleFactor: 2 });
  page.setDefaultTimeout(8000);
  page.on("console", msg => { if (msg.type() === "error") errors.push("console error"); });
  page.on("pageerror", () => errors.push("page error"));
  await page.exposeFunction("recordViolation", directive => errors.push("CSP " + directive));
  await page.addInitScript(() => document.addEventListener("securitypolicyviolation",
    event => window.recordViolation(event.effectiveDirective)));
  await page.exposeFunction("callMcp", async params => {
    let structuredContent;
    if (params.name === "ui_quota_refresh") {
      structuredContent = { captured_at_utc: new Date().toISOString().split(".")[0] + "Z",
        colab: { status: "unavailable" }, grok: { status: "unsupported" }, local_endpoints: [],
        antigravity: { status: "ok", groups: [{ name: "Google Built-in", buckets: [
          { name: "Flash", id: "Flash", remaining_fraction: 0.75 },
          { name: "Pro", id: "Pro", remaining_fraction: null }
        ] }] } };
    } else if (params.name === "ui_attestation_check") {
      structuredContent = { ok: false, verify_crypto: false, status: "present_unverified",
        verification_summary: {
          overall: "unverified",
          request_binding: "consistent",
          tls_binding: "disabled",
          gateway_quote: "present_unverified",
          model_execution: "unverified"
        } };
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
  async function capture(name) {
    const height = await find("body").evaluate(body => {
      document.activeElement?.blur();
      window.scrollTo(0, 0);
      return Math.ceil(body.getBoundingClientRect().height);
    });
    await page.setViewportSize({ width: 440, height: Math.max(840, height + 52) });
    await find("body").evaluate(async () => {
      await document.fonts.ready;
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    });
    assert.ok(await find("body").evaluate(body => body.getBoundingClientRect().bottom <= innerHeight),
      "Pane content clipped: " + name);
    const png = await page.screenshot({ fullPage: false, animations: "disabled" });
    for (const doc of [page, frame]) {
      assert.ok(await doc.locator("html").evaluate(el => el.scrollWidth <= el.clientWidth), "Horizontal overflow");
      const body = await doc.locator("body").innerText();
      assert.ok(!body.includes(root) && !/\bBearer\b|\bsk-[\w-]{8,}|\/(Users|home)\//i.test(body), "Sensitive data");
    }
    assert.equal(await find("#error").textContent(), "");
    assert.equal(await page.evaluate(() => window.__host.getMessageCount()), 0);
    assert.deepEqual(errors, []);
    const file = path.join(output, name + ".png");
    fs.writeFileSync(file, png);
    console.log(file, png.length, "bytes");
  }

  for (const hostName of ["app", "ide"]) {
    const desktop = hostName === "app";
    await page.goto("http://127.0.0.1:" + server.address().port + "/" + hostName);
    await find("#team").waitFor();
    await find('html[data-theme="' + (desktop ? "dark" : "light") + '"]').waitFor();
    await find("#mode").selectOption(desktop ? "swarm" : "council");
    await find("#preset").selectOption("custom");
    for (const id of [tee, second]) {
      await box(id).evaluate(input => input.click());
      assert.ok(await box(id).isChecked());
    }
    await find("#budget").fill("5");
    if (desktop) {
      await click("save");
      await visible("#feedback", "Default saved");
      await click("attach");
      await find("#attached").waitFor();
    }
    await capture(hostName + "-team");

    await click("t-usage");
    if (!desktop) await find("#group").selectOption("model");
    await visible("#summary td", desktop ? "Local / Self-hosted ($0)" : "local:lan");
    if (!desktop) await visible("#summary td", tee);
    await visible("#summary", /spend\$2\.00.*Calls2.*Remaining.*\$3\.00.*\$0\.42/);
    await click("refresh");
    await visible("#quota", /Flash75% left.*ProUnavailable.*Unsupported/);
    await capture(hostName + "-usage");

    await click("t-checks");
    await click("recheck");
    await visible("#report", "Local tools");
    await visible("#policy", "2 / 2 eligible");
    await visible("#attest-scope", "gateway/default");
    if (desktop) await click("verify");
    await visible("#evidence", desktop ? /Overallunverified.*Model executionunverified/i : "Attestation: Unchecked");
    await capture(hostName + "-checks");
  }
} finally {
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
