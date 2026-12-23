// The configuration form. Every field, label, limit and default comes from the server's schema.
import { api, color, h, report } from "./dom.js";

const root = document.getElementById("view-config");
const clone = (value) => JSON.parse(JSON.stringify(value));
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const SECTIONS = { // the seven categories in the brief
  agents: "Agent configuration", jobs: "Job configuration", economy: "Economic configuration",
  time: "Time and execution", communication: "Communication", visibility: "Information visibility", experiment: "Experiment",
};
const OPTIONS = {
  equal_turn: "Equal-turn", latency: "Latency-based", off: "Off", equalized: "Equalized (flat fee)",
  measured: "Measured (token-based)", arithmetic: "Generated arithmetic", file: "Question file",
};
let schema, baseline, types, config, issues = [], startRun, checking = 0;

export const currentConfig = () => config;

export async function setupConfig(onStart) {
  startRun = onStart;
  ({ schema, baseline, agent_types: types } = await api("/api/schema"));
  config = clone(baseline);
  render();
  check();
}

const get = (path) => path.split(".").reduce((o, k) => o?.[k], config);
function set(path, value) {
  const keys = path.split("."), last = keys.pop();
  keys.reduce((o, k) => o[k], config)[last] = value;
  check();
}

async function check() {
  const ticket = ++checking;
  try {
    const result = await api("/api/config/check", "POST", config);
    if (ticket !== checking) return;
    issues = result.issues;
    showIssues();
  } catch (error) { report(error); }
}

const refName = (prop) => (prop.$ref || "").split("/").pop();

function numeric(path, value, props = {}, nullable = false) {
  return h("input", { type: "number", step: "any", value: value ?? "", ...props, oninput: (e) => {
    const n = e.target.valueAsNumber;
    // An empty required number is sent as null, so the server reports it instead of a guess being made.
    set(path, Number.isNaN(n) ? null : n);
  }, placeholder: nullable ? "Not set" : null });
}

function field(section, key, prop) {
  const path = `${section}.${key}`, id = `f-${section}-${key}`, value = get(path);
  const variant = prop.anyOf?.find((p) => p.type !== "null") || prop;
  const nullable = Boolean(prop.anyOf), fixed = prop.fixed;
  let control;
  if (path === "agents.groups") control = groups();
  else if (path === "jobs.difficulties") control = difficulties();
  else if (variant.type === "boolean") control = h("input", { id, type: "checkbox", checked: value, disabled: fixed, onchange: (e) => { set(path, e.target.checked); mark(path); } });
  else if (variant.enum) control = h("select", { id, onchange: (e) => { set(path, e.target.value); mark(path); } }, variant.enum.map((o) => h("option", { value: o, selected: o === value }, OPTIONS[o] || o)));
  else if (variant.type === "number" || variant.type === "integer") {
    control = numeric(path, value, { id, disabled: fixed, step: variant.type === "integer" ? 1 : "any" }, nullable);
    control.addEventListener("input", () => mark(path));
  } else if (path === "agents.objective" || path === "experiment.notes") control = h("textarea", { id, rows: 2, value, oninput: (e) => { set(path, e.target.value); mark(path); } });
  else control = h("input", { id, type: "text", value: value ?? "", oninput: (e) => { set(path, e.target.value || (nullable ? null : "")); mark(path); } });

  const wide = ["agents.groups", "jobs.difficulties", "agents.objective", "experiment.notes"].includes(path);
  const about = h("div", {}, wide && !control.id ? h("strong", {}, prop.label) : h("label", { class: "name", for: id }, prop.label),
    prop.origin === "proposed" && h("span", { class: "tag" }, "Needs a decision"),
    fixed && h("span", { class: "tag" }, "Fixed"),
    prop.description && h("div", { class: "muted small" }, prop.description),
  );
  return h("div", { class: `field${wide ? " wide" : ""}${same(value, baseline[section][key]) ? "" : " changed"}`, "data-path": path }, about,
    h("div", { class: wide ? null : "control" }, control, prop.unit && h("span", { class: "muted" }, prop.unit), variant.type === "boolean" && h("span", {}, section === "visibility" ? "Visible to agents" : "On")));
}

function mark(path) {
  const [section, key] = path.split(".");
  root.querySelector(`[data-path="${section}.${key}"]`)?.classList.toggle("changed", !same(config[section][key], baseline[section][key]));
}

function groups() {
  const words = (key) => key[0].toUpperCase() + key.slice(1).replaceAll("_", " ").replace(/ s$/, " (s)");
  const labelled = (label, control, span) => h("label", { class: span ? "span" : null }, label, control);
  const update = (after) => { set("agents.groups", config.agents.groups); mark("agents.groups"); if (after) render(); };
  const box = h("div", {});
  config.agents.groups.forEach((g, i) => {
    const type = types.find((t) => t.name === g.agent_type), base = `agents.groups.${i}`;
    const num = (path, value, attrs, nullable) => { const n = numeric(path, value, attrs, nullable); n.addEventListener("input", () => mark("agents.groups")); return n; };
    const nested = (name, keys, empty) => keys.map(([key, label]) => labelled(label, h("input", {
      type: "number", step: "any", value: g[name]?.[key] ?? "", placeholder: name === "latency" && key === "base_s" ? String(type?.suggested_latency_s ?? config.time.default_latency_s) : "Not set",
      oninput: (e) => {
        const n = e.target.valueAsNumber, next = { ...(g[name] || empty) };
        if (Number.isNaN(n)) delete next[key]; else next[key] = n;
        g[name] = Object.keys(next).length ? next : null;
        update();
      },
    })));
    const params = Object.entries(type?.params_schema.properties || {}).map(([key, p]) => {
      const current = g.params[key] ?? p.default;
      const put = (v) => { if (v === undefined || v === "") delete g.params[key]; else g.params[key] = v; update(); };
      if (p.enum) return labelled(words(key), h("select", { title: p.description, onchange: (e) => put(e.target.value) }, p.enum.map((o) => h("option", { selected: o === current }, o))));
      if (p.type === "number" || p.type === "integer") return labelled(words(key), h("input", { type: "number", step: "any", title: p.description, value: current ?? "", oninput: (e) => put(Number.isNaN(e.target.valueAsNumber) ? undefined : e.target.valueAsNumber) }));
      if (p.type === "boolean") return labelled(words(key), h("input", { type: "checkbox", title: p.description, checked: current, onchange: (e) => put(e.target.checked) }));
      if (p.type === "string") return labelled(words(key), h("input", { title: p.description, value: current ?? "", oninput: (e) => put(e.target.value) }));
      return labelled(`${words(key)} (JSON)`, h("input", { title: p.description, value: JSON.stringify(current ?? (p.type === "object" ? {} : p.type === "array" ? [] : null)), oninput: (e) => {
        try { put(JSON.parse(e.target.value)); e.target.setCustomValidity(""); } catch { e.target.setCustomValidity("Not valid JSON"); }
        e.target.reportValidity();
      } }));
    });
    box.append(h("div", { class: "group", style: { "--key": color(i) } },
      h("div", { class: "row" }, h("strong", {}, `Group ${i + 1}`),
        config.agents.groups.length > 1 && h("button", { type: "button", class: "plain", onclick: () => { config.agents.groups.splice(i, 1); update(true); } }, "Remove group")),
      h("div", { class: "grid-fields" },
        labelled("Name", h("input", { value: g.name, oninput: (e) => { g.name = e.target.value; update(); } })),
        labelled("Number of agents", num(`${base}.count`, g.count, { step: 1, min: 0 })),
        labelled("Agent type", h("select", { onchange: (e) => {
          const next = types.find((t) => t.name === e.target.value);
          g.agent_type = next.name;
          g.params = Object.fromEntries(Object.entries(g.params).filter(([k]) => k in (next.params_schema.properties || {})));
          g.decision_timeout_s = next.interactive ? null : g.decision_timeout_s ?? 60;
          update(true);
        } }, !type && h("option", { selected: true }, g.agent_type), types.map((t) => h("option", { selected: t.name === g.agent_type }, t.name)))),
        labelled("Model label", h("input", { value: g.model_label, oninput: (e) => { g.model_label = e.target.value; update(); } }))),
      type && h("p", { class: "muted small" }, type.description),
      params.length > 0 && h("div", { class: "grid-fields" }, params),
      h("details", { open: Boolean(g.latency || g.inference_rates) || config.time.execution_mode === "latency" }, h("summary", {}, "Latency, inference rates and timeout"),
        h("div", { class: "grid-fields" },
          nested("latency", [["base_s", "Base latency (s)"], ["input_s_per_1k", "Seconds per 1,000 input tokens"], ["output_s_per_1k", "Seconds per 1,000 output tokens"]], {}),
          nested("inference_rates", [["input_credits_per_1k", "Credits per 1,000 input tokens"], ["output_credits_per_1k", "Credits per 1,000 output tokens"]], {}),
          labelled("Decision timeout (real seconds)", num(`${base}.decision_timeout_s`, g.decision_timeout_s, {}, true))))));
  });
  box.append(h("button", { type: "button", style: { "margin-top": "10px" }, onclick: () => {
    const names = config.agents.groups.map((g) => g.name);
    let n = names.length + 1;
    while (names.includes(`group ${n}`)) n++;
    config.agents.groups.push({ name: `group ${n}`, count: 0, agent_type: "greedy", model_label: "", params: {}, latency: null, inference_rates: null, decision_timeout_s: 60 });
    update(true);
  } }, "Add group"));
  return box;
}

function difficulties() {
  const list = config.jobs.difficulties;
  const update = (after) => { set("jobs.difficulties", list); mark("jobs.difficulties"); if (after) render(); };
  const cell = (d, key, scale = 1) => h("input", { type: key === "name" ? "text" : "number", step: "any", "aria-label": `${d.name} ${key}`, value: key === "name" ? d.name : +(d[key] * scale).toFixed(6), oninput: (e) => {
    d[key] = key === "name" ? e.target.value : Number.isNaN(e.target.valueAsNumber) ? null : e.target.valueAsNumber / scale;
    update();
  } });
  return h("div", {}, h("table", {}, h("thead", {}, h("tr", {}, ["Difficulty", "Payout (credits)", "Share (%)", ""].map((t) => h("th", {}, t)))),
    h("tbody", {}, list.map((d, i) => h("tr", {}, h("td", {}, cell(d, "name")), h("td", {}, cell(d, "payout")), h("td", {}, cell(d, "share", 100)),
      h("td", {}, list.length > 1 && h("button", { type: "button", class: "plain", onclick: () => { list.splice(i, 1); update(true); } }, "Remove")))))),
    h("button", { type: "button", style: { "margin-top": "8px" }, onclick: () => { list.push({ name: `level ${list.length + 1}`, payout: 5, share: 0 }); update(true); } }, "Add difficulty"));
}

async function savedOptions(select) {
  const list = await api("/api/configs");
  const part = (kind, label) => { const items = list.filter((c) => c.kind === kind); return items.length ? h("optgroup", { label }, items.map((c) => h("option", { value: `${c.kind}/${c.name}` }, c.name))) : null; };
  select.replaceChildren(h("option", { value: "" }, "Load a configuration…"), ...[part("saved", "Saved"), part("example", "Examples")].filter(Boolean));
}

function adopt(next) {
  config = { ...clone(baseline), ...clone(next) };
  render();
  return check();
}

function render() {
  const picker = h("select", { "aria-label": "Load a configuration", onchange: async (e) => {
    if (!e.target.value) return;
    try { await adopt(await api(`/api/configs/${e.target.value.split("/").map(encodeURIComponent).join("/")}`)); report(); } catch (error) { report(error); }
  } });
  savedOptions(picker).catch(report);
  const file = h("input", { type: "file", accept: ".json,application/json", hidden: true, onchange: async () => {
    try {
      const result = await api("/api/config/check", "POST", JSON.parse(await file.files[0].text()));
      if (!result.config) throw new Error(`This file is not a valid configuration. ${result.issues[0].path}: ${result.issues[0].message}`);
      await adopt(result.config); report();
    } catch (error) { report(error instanceof SyntaxError ? new Error("This file is not valid JSON.") : error); }
  } });
  root.replaceChildren(
    h("nav", { class: "toc", "aria-label": "Settings" }, h("div", {}, Object.entries(SECTIONS).map(([key, title]) => h("a", { href: `#s-${key}`, "data-section": key }, title)))),
    h("div", {}, Object.entries(SECTIONS).map(([key, title]) => {
      const definition = schema.$defs[refName(schema.properties[key])];
      return h("section", { class: "section", id: `s-${key}` }, h("h2", {}, title), Object.entries(definition.properties).map(([name, prop]) => field(key, name, prop)));
    })),
    h("div", { class: "side" },
      h("button", { type: "button", class: "primary", id: "start", onclick: () => startRun(config) }, "Start simulation"),
      h("div", { id: "issues", "aria-live": "polite" }),
      h("div", { class: "stack" }, picker,
        h("button", { type: "button", onclick: async (e) => {
          try { await api(`/api/configs/saved/${encodeURIComponent(config.experiment.name)}`, "PUT", config); await savedOptions(picker); report(); e.target.textContent = `Saved ${config.experiment.name}`; } catch (error) { report(error); }
        } }, "Save configuration"),
        h("button", { type: "button", onclick: () => {
          const url = URL.createObjectURL(new Blob([JSON.stringify(config, null, 2)], { type: "application/json" }));
          h("a", { href: url, download: `${config.experiment.name}.json` }).click();
          setTimeout(() => URL.revokeObjectURL(url), 1000);
        } }, "Export JSON"),
        h("button", { type: "button", onclick: () => file.click() }, "Import JSON"), file,
        h("button", { type: "button", onclick: () => adopt(baseline) }, "Reset to baseline")),
      h("p", { class: "muted small", style: { margin: 0 } }, "Configurations are saved under the experiment name.")));
  showIssues();
}

function showIssues() {
  root.querySelectorAll(".field > .issue").forEach((n) => n.remove());
  root.querySelectorAll(".flag").forEach((n) => n.remove());
  const flagged = new Set();
  for (const issue of issues) {
    const [section, key] = issue.path.split(".");
    root.querySelector(`[data-path="${section}.${key}"]`)?.append(h("p", { class: `issue ${issue.level}` }, issue.message));
    if (issue.level === "error" && !flagged.has(section)) { flagged.add(section); root.querySelector(`[data-section="${section}"]`)?.append(h("span", { class: "flag" }, " !")); }
  }
  const errors = issues.filter((i) => i.level === "error"), warnings = issues.length - errors.length;
  const box = document.getElementById("issues");
  if (!box) return;
  document.getElementById("start").disabled = errors.length > 0;
  box.replaceChildren(errors.length
    ? h("div", {}, h("strong", {}, `Fix ${errors.length} ${errors.length === 1 ? "problem" : "problems"} to start`), h("ul", {}, errors.map((e) => h("li", { class: "issue" }, e.message))))
    : h("span", {}, warnings ? `Ready to run, with ${warnings} ${warnings === 1 ? "warning" : "warnings"}.` : "Ready to run."));
}
