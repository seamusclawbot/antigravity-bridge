import "./csp-init";
import { App, applyDocumentTheme, applyHostStyleVariables } from "@modelcontextprotocol/ext-apps";
import type { Mode, Selection, Team, Usage, Report, Evidence, Quota, Saved, Validation, Open } from "./types";
import "./styles.css";

const app = new App({ name: "Antigravity Bridge", version: "1.0.0" }, {});
const el = (id: string) => document.getElementById(id)!;
const input = (id: string) => el(id) as HTMLInputElement;
const select = (id: string) => el(id) as HTMLSelectElement;
const button = (id: string) => el(id) as HTMLButtonElement;
const title = (s: string) => s.charAt(0).toUpperCase() + s.slice(1).replaceAll("_", " ");
const money = (n: number) => n.toLocaleString("en-US", {
  style: "currency", currency: "USD", maximumFractionDigits: 6
});
function node<K extends keyof HTMLElementTagNameMap>(tag: K, text = "", cls = "") {
  const item = document.createElement(tag);
  item.textContent = text;
  item.className = cls;
  return item;
}
function line(label: string, value: string, tone = "") {
  const row = node("div", "", "line");
  row.append(node("span", label), node("strong", value, tone));
  return row;
}
function messages(target: HTMLElement, data: { errors: string[]; warnings: string[] }) {
  for (const error of data.errors) target.append(node("div", error, "danger"));
  for (const warning of data.warnings) target.append(node("div", warning, "warning"));
}
async function call<T>(name: string, args: Record<string, unknown> = {}): Promise<T> {
  const result = await app.callServerTool({ name, arguments: args });
  const data = result.structuredContent;
  if (!data) throw Error("No assistant data returned. Retry the operation.");
  if (data.conflict) banner("Defaults changed elsewhere. Reload before saving.");
  if (data.corrupt) banner("Preferences are corrupt. Restore or move ui_state.json, then reload.");
  if ((result.isError || data.error) && !(data.corrupt && name === "ui_team_state")) {
    throw Error(Array.isArray(data.errors) ? data.errors.join(" ") : String(data.error ?? "Operation failed"));
  }
  return data as T;
}
function action(id: string, run: () => Promise<void>) {
  const control = button(id);
  control.onclick = async () => {
    control.disabled = true;
    control.setAttribute("aria-busy", "true");
    el("error").textContent = "";
    try { await run(); }
    catch (error) { el("error").textContent = error instanceof Error ? error.message : "Operation failed"; }
    finally {
      control.removeAttribute("aria-busy");
      control.disabled = false;
      permissions();
    }
  };
}

const tabs = [...document.querySelectorAll<HTMLButtonElement>('[role="tab"]')];
function show(id: string) {
  for (const tab of tabs) {
    const panel = tab.getAttribute("aria-controls")!;
    const active = panel === id;
    tab.tabIndex = active ? 0 : -1;
    tab.setAttribute("aria-selected", String(active));
    el(panel).hidden = !active;
  }
}
tabs.forEach((tab, i) => {
  tab.onclick = () => show(tab.getAttribute("aria-controls")!);
  tab.onkeydown = event => {
    const next = new Map([["ArrowLeft", i + 2], ["ArrowRight", i + 1], ["Home", 0], ["End", 2]]).get(event.key);
    if (next === undefined) return;
    event.preventDefault();
    tabs[next % tabs.length].click();
    tabs[next % tabs.length].focus();
  };
});

let team: Team;
let usage: Usage;
let report: Report | undefined;
let panel: string[] = [];
let snapshot = "";
let connected = false;
const mode = () => select("mode").value as Mode;
const budget = () => input("budget").validity.valid && input("budget").value
  ? input("budget").valueAsNumber : null;
function selection(): Selection {
  return { mode: mode(), preset: select("preset").value, panel: [...panel],
    tee_only: input("tee").checked, dlp_mode: select("dlp").value, budget_target_usd: budget() };
}
function permissions() {
  const capabilities = app.getHostCapabilities();
  const enabled = !!(capabilities && "updateModelContext" in capabilities && capabilities.updateModelContext);
  button("attach").disabled = button("detach").disabled = !enabled;
  el("hint").hidden = enabled;
  button("save").disabled = !el("banner").hidden;
}
function banner(reason: string) {
  el("banner").hidden = false;
  el("reason").textContent = reason;
  permissions();
}
const descriptions = {
  swarm: "Set preferred models, privacy/DLP policy, and an advisory budget target to attach to your next prompt or /swarm run. Existing skills and subagents remain available.",
  council: "Select 2–4 council-callable models for a concurrent adversarial review (agy-bridge council / diff-review) synthesizing Consensus Issues vs. Unique Catches."
};
let source = "";
function loadDefaults() {
  const picker = select("mode");
  for (const option of picker.options) {
    const key = option.value as Mode;
    option.title = team.mode_descriptions?.[key] || descriptions[key];
  }
  picker.title = picker.selectedOptions[0].title;
  el("description").textContent = picker.title;
  source = "";
  el("sources").replaceChildren(...(team.sources ?? []).map(s => {
    const local = s.auth_kind === "none";
    const pill = node("button", local ? "Local · No key" : s.label + " · " + s.auth_label,
      s.auth_ready ? "ready" : "");
    pill.type = "button";
    pill.setAttribute("aria-pressed", "false");
    pill.onclick = () => {
      source = source === s.id ? "" : s.id;
      for (const item of el("sources").children)
        item.setAttribute("aria-pressed", String(item === pill && !!source));
      models();
    };
    return pill;
  }));
  const saved = team.defaults[mode()];
  const preset = Object.hasOwn(team.presets, saved.preset) ? team.presets[saved.preset] : [];
  panel = [...(saved.panel.length || mode() === "swarm" ? saved.panel : preset)];
  select("preset").value = saved.preset;
  select("dlp").value = saved.dlp_mode;
  input("tee").checked = saved.tee_only;
  input("budget").value = String(saved.budget_target_usd ?? "");
  input("search").value = "";
  models();
  changed();
}
function loadTeam(data: Team, current: Mode) {
  team = data;
  select("mode").value = current;
  select("preset").replaceChildren(...["custom", ...Object.keys(team.presets)].map(k => new Option(title(k), k)));
  select("dlp").replaceChildren(...team.dlp_modes.map(k => new Option(k, k)));
  el("banner").hidden = true;
  if (team.corrupt) banner("Preferences are corrupt. Restore or move ui_state.json, then reload.");
  loadDefaults();
  permissions();
}
function changed() {
  const key = JSON.stringify(panel);
  const preset = select("preset");
  if (JSON.stringify(team.presets[preset.value]) !== key)
    preset.value = Object.keys(team.presets).find(k => JSON.stringify(team.presets[k]) === key) ?? "custom";
  el("feedback").replaceChildren();
  el("count").textContent = mode() === "council" ? panel.length + " / 4" : panel.length + " selected";
  el("attached").hidden = !snapshot;
  el("drift").hidden = input("budget").validity.valid && snapshot === JSON.stringify(selection());
  report = undefined;
  checks();
  spend();
}
function models() {
  const list = el("models");
  list.replaceChildren();
  const query = input("search").value.trim().toLowerCase();
  const catalog = new Map(team.models.map(m => [m.id, m]));
  for (const id of new Set([...panel, ...catalog.keys()])) {
    const m = catalog.get(id);
    if (source && source !== m?.source) continue;
    if (![id, m?.provider, m?.source, m?.host_label].join(" ").toLowerCase().includes(query)) continue;
    const row = node("label", "", "model");
    const box = node("input");
    box.type = "checkbox";
    box.checked = panel.includes(id);
    box.onchange = () => {
      panel = box.checked ? [...panel, id] : panel.filter(item => item !== id);
      changed();
    };
    const details = node("span", id);
    const price = m?.price_tier ?? (m?.prompt_price != null && m.completion_price != null
      ? "$" + m.prompt_price + "/$" + m.completion_price : null);
    details.append(node("small", [m?.provider ?? (m ? "Unknown provider" : "Outside cache"),
      price, m?.context_length != null ? m.context_length + " ctx" : null].filter(v => v != null).join(" · ")));
    row.append(box, details);
    if (m) {
      const badges = node("span", "", "badges");
      const host = node("b", m.host_label, m.tee_eligible ? "success" : "badge");
      if (m.tee_eligible) host.title = "Hosted on NEAR AI confidential compute; run gateway preflight in Checks tab";
      badges.append(host);
      if (m.auth_ready === false) {
        const auth = node("b", "Auth needed", "badge");
        auth.title = m.auth_label;
        badges.append(auth);
      }
      if (m.council_eligible === false) badges.append(node("b", "Swarm only", "badge"));
      details.append(badges);
    }
    list.append(row);
  }
  if (!list.childElementCount) list.append(node("small", query ? "No matches" : "No cached models"));
}
input("search").oninput = models;
select("mode").onchange = loadDefaults;
select("preset").onchange = () => {
  panel = [...(team.presets[select("preset").value] ?? [])];
  models();
  changed();
};
for (const id of ["budget", "tee", "dlp"]) el(id).oninput = changed;

function editAction(id: string, run: () => Promise<void>) {
  action(id, async () => {
    if (id !== "detach" && id !== "reload" && !input("budget").reportValidity()) return;
    const editor = el("editor") as HTMLFieldSetElement;
    editor.disabled = true;
    const feedback = el("feedback");
    feedback.replaceChildren();
    try { await run(); }
    catch (error) { feedback.append(node("div", String(error), "danger")); }
    finally { editor.disabled = false; }
  });
}
editAction("reload", async () => loadTeam(await call<Team>("ui_team_state", { mode: mode() }), mode()));
editAction("save", async () => {
  const saved = await call<Saved>("ui_team_save", { ...selection(), expected_revision: team.revision });
  team.defaults = saved.defaults;
  team.revision = saved.revision;
  el("feedback").append(node("div", "Default saved", "success"));
});
editAction("attach", async () => {
  const res = await call<Validation>("ui_team_validate", { ...selection() });
  messages(el("feedback"), res);
  if (!res.valid || !res.attachment) return;
  const text = JSON.stringify(res.attachment);
  const result = await app.updateModelContext({ content: [{ type: "text", text,
    _meta: { "com.google.antigravity/ui": { label: res.attachment_label } } }] });
  if ((result as { isError?: boolean } | undefined)?.isError) throw Error("Attachment declined by host");
  const a = res.attachment;
  snapshot = JSON.stringify({ mode: a.mode, preset: a.preset, panel: a.panel,
    tee_only: a.tee_only, dlp_mode: a.dlp_mode, budget_target_usd: a.budget_target_usd });
  el("attached").hidden = false;
  el("drift").hidden = snapshot === JSON.stringify(selection());
});
editAction("detach", async () => {
  const result = await app.updateModelContext({ content: [] });
  if ((result as { isError?: boolean } | undefined)?.isError) throw Error("Detach declined by host");
  snapshot = "";
  el("attached").hidden = true;
});

function unhealthy() {
  return usage.health.corrupt_lines > 0 || usage.health.dropped_records > 0;
}
function spend() {
  const target = budget();
  const summary = el("summary");
  const card = node("div", "", "card");
  card.append(line("NEAR AI spend", money(usage.spend_usd)), line("Calls", String(usage.calls)),
    line("Tokens", usage.tokens.toLocaleString()));
  if (target != null) {
    const bar = node("progress");
    bar.max = target || 1;
    bar.value = target === 0 && usage.spend_usd > 0 ? 1 : usage.spend_usd;
    bar.setAttribute("aria-label", "Budget used");
    const left = target - usage.spend_usd;
    card.append(line(title(mode()) + " target", money(target)), bar,
      line("Remaining (advisory)", money(left), left < 0 ? "warning" : ""), node("small", usage.enforcement_note));
  }
  summary.replaceChildren(card);
  if (unhealthy()) summary.append(node("div",
    `Ledger · ${usage.health.corrupt_lines} corrupt lines, ${usage.health.dropped_records} dropped records`, "warning"));
  const table = node("table");
  const header = table.createTHead().insertRow();
  for (const name of [title(usage.group_by), "Calls", "Tokens", "USD"]) header.append(node("th", name));
  const body = table.createTBody();
  for (const [name, group] of Object.entries(usage.groups)) {
    const row = body.insertRow();
    const label = usage.group_by === "peer"
      ? usage.peer_labels?.[name] ?? (name === "local" ? "Local / Self-hosted ($0)" : name)
      : name;
    for (const value of [label, group.count, group.prompt_tokens + group.completion_tokens, money(group.cost_usd)])
      row.insertCell().textContent = String(value);
  }
  summary.append(body.rows.length ? table : node("small", "No ledger entries in this window."),
    line("Local savings (estimated)", money(usage.estimated_savings_usd), "success"),
    node("small", (usage.usage_scope_note ?? "Built-in Google Antigravity usage appears under Provider quota.") +
      " See Provider quota → Antigravity."));
}
let request = 0;
async function updateUsage() {
  const ticket = ++request;
  el("error").textContent = "";
  try {
    const data = await call<Usage>("ui_usage_summary", { window: select("window").value,
      group_by: select("group").value, budget_target_usd: budget() });
    if (ticket !== request) return;
    usage = data;
    spend();
    checks();
  } catch (error) {
    if (ticket !== request) return;
    select("window").value = usage.window;
    select("group").value = usage.group_by;
    el("error").textContent = String(error);
  }
}
select("window").onchange = select("group").onchange = updateUsage;
const status = (value?: string | null) => title(value || "unavailable");
action("refresh", async () => {
  const q = await call<Quota>("ui_quota_refresh", { timeout: 6, check_local: false });
  const out = el("quota");
  out.replaceChildren(node("small", q.captured_at_utc), line("Antigravity", status(q.antigravity.status)));
  for (const group of q.antigravity.groups) {
    for (const b of group.buckets) {
      const fraction = b.remaining_fraction;
      out.append(line([group.name, b.id, b.window].filter(Boolean).join(" · ") || "Bucket",
        fraction == null ? "Unavailable" : (fraction * 100).toLocaleString() + "% left"));
    }
  }
  out.append(line("Colab", status(q.colab.status)), line("CU balance", String(q.colab.balance_cu ?? "Unavailable")),
    line("Grok", status(q.grok.status)));
});

function checks() {
  const out = el("report");
  out.replaceChildren();
  if (report) {
    const c = report.checks;
    const ledger = unhealthy() ? "Check ledger" : usage.health.exists ? "OK" : "No ledger";
    out.append(line("Local tools", report.ready ? "Ready" : "Blocked", report.ready ? "success" : "danger"),
      line("Custom model sync", status(c.custom_models_sync.status)), line("Ledger", c.ledger?.status ?? ledger));
    for (const [name, peer] of Object.entries(c.peers)) out.append(line(title(name), status(peer.status)));
    out.append(line("Team policy", report.policy_valid ? "Valid" : "Invalid", report.policy_valid ? "success" : "danger"));
    for (const issue of report.blocking_issues) out.append(node("div", issue, "danger"));
    messages(out, report);
  } else out.append(node("small", "Team changed. Recheck to validate this selection."));
  const eligible = report?.tee_eligible_count ?? panel.filter(id => team.models.some(m => m.id === id && m.tee_eligible)).length;
  el("policy").replaceChildren(line("DLP policy", select("dlp").value),
    line("TEE-hosted", eligible + " / " + (report?.selected_count ?? panel.length) + " eligible"));
}
action("recheck", async () => {
  const current = selection();
  const { mode, panel, tee_only, dlp_mode } = current;
  const data = await call<Report>("ui_readiness", { mode, panel, tee_only, dlp_mode });
  if (JSON.stringify(current) !== JSON.stringify(selection())) return;
  report = data;
  checks();
});
action("verify", async () => {
  const out = el("evidence");
  out.textContent = "Gateway attestation: Checking…";
  try {
    const data = await call<Evidence>("ui_attestation_check", { verify_crypto: input("crypto").checked });
    out.replaceChildren(line(data.verify_crypto ? "Gateway attestation (full crypto)" : "Gateway attestation (basic)",
      data.ok ? (data.verify_crypto ? "Verified (gateway)" : "Evidence valid (gateway)") : "Failed", data.ok ? "success" : "danger"));
    for (const key of ["overall", "request_binding", "tls_binding", "gateway_quote", "model_execution"])
      out.append(line(title(key), String(data.verification_summary[key] ?? "Unavailable")));
    out.append(node("small", "Scope: NEAR AI gateway/default preflight (not per-model verification)."));
  } catch (error) {
    out.textContent = "Gateway attestation: Unavailable";
    throw error;
  }
});

let initial = "team";
function hydrate(data: Open) {
  request++;
  usage = data.usage;
  select("window").value = usage.window;
  select("group").value = usage.group_by;
  loadTeam(data.team, data.team.mode);
  report = data.readiness;
  checks();
  show(data.initial_tab ?? initial);
  el("error").textContent = "";
  el("loading").hidden = true;
  document.querySelector("main")!.hidden = false;
}
function theme(context: Partial<NonNullable<ReturnType<typeof app.getHostContext>>>) {
  if (context.theme) applyDocumentTheme(context.theme);
  if (context.styles?.variables) applyHostStyleVariables(context.styles.variables);
}
app.ontoolinput = event => {
  if (typeof event.arguments?.tab === "string") initial = event.arguments.tab;
};
app.ontoolresult = result => {
  const data = result.structuredContent;
  if (data?.team && data.usage && data.readiness) hydrate(data as unknown as Open);
  else el("error").textContent = String(data?.error ?? "Unable to open assistant. Retry.");
};
app.onhostcontextchanged = context => { theme(context); permissions(); };
async function connect() {
  await app.connect();
  connected = true;
  theme(app.getHostContext() ?? {});
  permissions();
}
action("retry", async () => {
  if (!connected) await connect();
  if (el("loading").hidden) return;
  const team = await call<Team>("ui_team_state");
  const usage = await call<Usage>("ui_usage_summary");
  const readiness = await call<Report>("ui_readiness");
  if (!el("loading").hidden) hydrate({ team, usage, readiness, initial_tab: initial });
});
connect().catch(() => { el("error").textContent = "Connect to an MCP host and retry."; });
