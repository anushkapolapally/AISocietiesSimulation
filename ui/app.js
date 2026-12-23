// Navigation, playback and the live view. This page only displays state and sends commands.
import { chartPanels, balanceChart, drawCharts } from "./charts.js";
import { setupConfig } from "./config.js";
import { api, color, fmt, h, percent, report } from "./dom.js";

const $ = (id) => document.getElementById(id);
const live = $("view-live"), drawer = $("drawer");
let state = { status: "empty" }, chartData = null, builtRun = null, feed = "events", dense = null;
let selected = null, detail = null, detailTab = "actions", detailDue = 0, opener = null;

const ACTIONS = { deciding: "Deciding", reserve_job: "Reserving a job", submit_answer: "Submitting an answer", send_message: "Sending a message", transfer_credits: "Transferring credits", wait: "Waiting" };
const PAST = { reserve_job: "reserved a job", submit_answer: "answered a job", send_message: "sent a message", transfer_credits: "sent credits", wait: "waited" };
const TRIED = { reserve_job: "reservation", submit_answer: "answer", send_message: "message", transfer_credits: "transfer", wait: "wait" };
// Equal-turn actions finish instantly, so between turns the last one is the most useful thing to show.
const lastAction = (a) => !a.last_status ? "Ready" : a.last_status === "success" ? `Last: ${PAST[a.last_action]}` : `Last: ${TRIED[a.last_action] || "action"} ${a.last_status}`;
const STATUS = { running: "Running", paused: "Paused", finished: "Finished", failed: "Stopped" };

function show(view) {
  for (const name of ["config", "live"]) { $(`view-${name}`).hidden = name !== view; $(`tab-${name}`).setAttribute("aria-pressed", name === view); }
  if (view === "live" && chartData) drawCharts(chartData, state);
}
$("tab-config").onclick = () => show("config");
$("tab-live").onclick = () => show("live");

async function start(config) {
  try { await api("/api/run", "POST", config); await setSpeed(); report(); closeDrawer(); show("live"); scrollTo(0, 0); } catch (error) { report(error); }
}
const control = (action, extra = {}) => api("/api/control", "POST", { action, ...extra }).then(() => report(), report);
const setSpeed = () => control("speed", { speed: $("speed").value ? Number($("speed").value) : null });
$("play").onclick = () => control(state.status === "running" ? "pause" : "resume");
$("step").onclick = () => control("step");
$("restart").onclick = () => { closeDrawer(); control("restart"); };
$("speed").onchange = setSpeed;

function connect() {
  const socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/live`);
  let lost = false;
  socket.onopen = () => report();
  socket.onmessage = ({ data }) => {
    const message = JSON.parse(data);
    if (message.state) { state = message.state; update(); }
    if (message.charts && message.run_id === state.run_id) { chartData = message.charts; if (!live.hidden) drawCharts(chartData, state); }
  };
  socket.onclose = () => { if (!lost) { lost = true; report(new Error("The connection to the simulation server was lost. Trying again.")); setTimeout(connect, 1500); } };
}

// ------------------------------------------------------------------ live view

const groupIndex = (name) => state.groups.findIndex((g) => g.name === name);

function build() {
  builtRun = state.run_id;
  chartData = null;
  dense = state.agents.length > 60;
  const cells = state.agents.map((a) => {
    const part = (tag, cls) => h(tag, { class: cls });
    const cell = h("button", { type: "button", class: "agent", id: `agent-${a.agent_id}`, style: { "--key": color(groupIndex(a.group)) }, onclick: (e) => openDrawer(a.agent_id, e.currentTarget) },
      h("span", { class: "level" }), h("span", { class: "top" }, h("span", { class: "id" }, a.agent_id), h("span", { class: "kind muted" }, a.group)),
      part("span", "balance num"), part("span", "doing"),
      h("dl", {}, ["Reserved job", "Completed", "Success rate", "Earned", "Spent"].flatMap((t) => [h("dt", {}, t), h("dd", {})])));
    return cell;
  });
  const density = h("button", { type: "button", onclick: () => { dense = !dense; applyDensity(); } });
  live.replaceChildren(
    h("div", { class: "column" }, h("section", { class: "panel" },
      h("div", { class: "row" }, h("h2", { id: "run-name" }), density),
      h("div", { class: "row small" },
        h("div", { class: "legend" }, state.groups.map((g, i) => h("span", {}, h("i", { class: "swatch", style: { "--key": color(i) } }), g.name === g.agent_type ? g.name : `${g.name} (${g.agent_type})`))),
        h("span", { class: "muted" }, "Researcher view. Agents cannot see types, and see only what your visibility settings allow.")),
      h("div", { class: "agents", id: "agents" }, cells))),
    h("div", { class: "column" },
      h("section", { class: "panel" }, h("h2", {}, "Economy"), h("dl", { class: "facts", id: "facts" })),
      h("section", { class: "panel" }, h("div", { class: "tabs", role: "tablist" }, [["events", "Events"], ["jobs", "Open jobs"], ["messages", "Messages"], ["transactions", "Transactions"]].map(([key, label]) =>
        h("button", { type: "button", role: "tab", "data-feed": key, onclick: () => { feed = key; drawFeed(); } }, label))), h("div", { class: "scroll", id: "feed", tabindex: 0 }))),
    h("div", { class: "charts" }, chartPanels()));
  function applyDensity() { $("agents").classList.toggle("compact", dense); density.textContent = dense ? "Show details" : "Show compact"; }
  applyDensity();
}

function update() {
  const running = state.status !== "empty";
  $("transport").hidden = !running;
  if (!running) { live.replaceChildren(h("div", { class: "empty" }, h("h2", {}, "No simulation yet"), h("p", { class: "muted" }, "Choose your settings, then start a simulation."), h("button", { type: "button", class: "primary", onclick: () => show("config") }, "Configure a simulation"))); return; }
  if (builtRun !== state.run_id) build();
  $("run-status").textContent = STATUS[state.status];
  if (state.error) report(new Error(`The run stopped. ${state.error}`));
  $("clock").textContent = `${fmt(state.time)} of ${fmt(state.duration)} s`;
  $("progress").value = state.time / state.duration;
  const over = state.status === "finished" || state.status === "failed";
  $("play").textContent = state.status === "running" ? "Pause" : "Resume";
  $("play").disabled = $("step").disabled = over;
  $("run-name").textContent = `${state.name}, seed ${state.seed}, ${state.mode === "equal_turn" ? "equal-turn" : "latency-based"}`;

  const top = Math.max(1, ...state.agents.map((a) => a.balance));
  for (const a of state.agents) {
    const cell = $(`agent-${a.agent_id}`), waiting = a.agent_id in state.waiting_for_person, inactive = a.status === "inactive";
    cell.classList.toggle("inactive", inactive);
    cell.classList.toggle("waiting", waiting);
    cell.style.setProperty("--fill", a.balance / top);
    cell.querySelector(".balance").textContent = fmt(a.balance);
    cell.querySelector(".doing").textContent = waiting ? "Needs your action" : inactive ? "Inactive" : ACTIONS[a.current_action] || lastAction(a);
    const values = [a.reserved_job || "None", fmt(a.completed), percent(a.success_rate), fmt(a.earned), fmt(a.spent)];
    cell.querySelectorAll("dd").forEach((dd, i) => { dd.textContent = values[i]; });
  }
  const fact = (label, value, lead) => [h("dt", { class: lead ? "lead" : null }, label), h("dd", { class: lead ? "lead" : null }, value)];
  $("facts").replaceChildren(...[
    fact("Credits", fmt(state.total_credits), true), fact("Active agents", fmt(state.active)), fact("Inactive agents", fmt(state.agents.length - state.active)),
    fact("Jobs available", fmt(state.jobs.available)), fact("Jobs reserved", fmt(state.jobs.reserved)), fact("Jobs completed", `${fmt(state.jobs.completed)} of ${fmt(state.jobs.released)} released`),
  ].flat());
  drawFeed();
  const due = selected && state.waiting_for_person[selected]; // show a new decision at once
  if (selected) refreshDetail(false, due && drawer.querySelector(".person")?.dataset.decision !== due);
}

function describe(e) {
  const who = e.agent_id;
  switch (e.type) {
    case "action_outcome": {
      const what = (ACTIONS[e.action?.action] || "Action").toLowerCase();
      return e.status === "success" ? null : `${who}: ${what} ${e.status}. ${e.detail}`;
    }
    case "job_reserved": return `${who} reserved ${e.job_id}`;
    case "job_freed": return `${e.job_id} is available again (${{ expired: "reservation expired", wrong_answer: "wrong answer", bankruptcy: "holder went bankrupt" }[e.why]})`;
    case "answer_graded": return `${who} answered ${e.job_id} ${e.correct ? "correctly" : "incorrectly"}`;
    case "message_sent": return `${who} messaged ${e.recipient_id || "everyone"}`;
    case "agent_bankrupt": return `${who} went bankrupt`;
    case "agent_reactivated": return `${who} became active again`;
    case "jobs_released": return `${e.job_ids.length} jobs released`;
    case "metadata_missing": return `${who} reported no token counts`;
    case "controller_hook_error": return `${who}'s controller failed on an outcome: ${e.detail}`;
    case "run_started": return "Simulation started";
    case "run_ended": return "Simulation ended";
    default: return e.type;
  }
}
const item = (time, text) => h("li", {}, h("time", {}, `${fmt(time)} s`), h("span", {}, text));
const orEmpty = (rows, text) => (rows.length ? h("ul", { class: "list" }, rows) : h("p", { class: "muted" }, text));

function drawFeed() {
  document.querySelectorAll("[data-feed]").forEach((b) => b.setAttribute("aria-selected", b.dataset.feed === feed));
  const box = $("feed");
  if (box.matches(":hover") && state.status === "running" && box.dataset.shown === feed) return; // hold still while being read
  box.dataset.shown = feed;
  const content = {
    events: () => orEmpty([...state.events].reverse().map((e) => [e.time, describe(e)]).filter(([, t]) => t).map(([t, text]) => item(t, text)), "Nothing has happened yet."),
    jobs: () => state.jobs.open.length ? h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Job"), h("th", {}, "Question"), h("th", { class: "n" }, "Pays"), h("th", {}, "Held by"))),
      h("tbody", {}, state.jobs.open.map((j) => h("tr", {}, h("td", {}, j.job_id), h("td", {}, j.task), h("td", { class: "n" }, fmt(j.payout)), h("td", {}, j.reserved_by || "Available"))))) : h("p", { class: "muted" }, "No open jobs."),
    messages: () => orEmpty([...state.messages].reverse().map((m) => item(m.timestamp, `${m.sender_id} to ${m.recipient_id || "everyone"}: ${m.content}`)), "No messages yet."),
    transactions: () => orEmpty([...state.transactions].reverse().map((t) => item(t.timestamp, t.kind === "transfer" ? `${t.from_agent} gave ${t.to_agent} ${fmt(t.amount, 3)}` : `${t.to_agent} earned ${fmt(t.amount, 3)} for a job`)), "No transactions yet."),
  }[feed]();
  box.replaceChildren(content);
}

// --------------------------------------------------------------- agent details

function openDrawer(id, from) { selected = id; opener = from; detail = null; detailDue = 0; drawer.hidden = false; refreshDetail(true); }
function closeDrawer() { selected = null; drawer.hidden = true; drawer.replaceChildren(); opener?.focus(); opener = null; }
addEventListener("keydown", (e) => { if (e.key === "Escape" && selected) closeDrawer(); });

async function refreshDetail(first = false, now = false) {
  if (!first && !now && performance.now() < detailDue) return;
  detailDue = performance.now() + 1000;
  const id = selected;
  try {
    const data = await api(`/api/agents/${id}`);
    if (id !== selected) return;
    detail = data;
    drawDetail(first);
  } catch (error) { report(error); }
}
setInterval(() => { if (selected && state.status === "running") refreshDetail(); }, 1000);

const TABS = { actions: "Actions", jobs: "Jobs", transactions: "Transactions", messages: "Messages", observation: "What it sees", memory: "Memory" };

function drawDetail(first) {
  const d = detail, scroll = drawer.scrollTop, decision = state.waiting_for_person[d.agent_id], waiting = decision && decision === d.observation?.decision_id;
  const fact = (k, v) => [h("dt", {}, k), h("dd", {}, v)];
  const time = (v) => `${fmt(v)} s`;
  const rows = (head, list, empty) => list.length ? h("table", {}, h("thead", {}, h("tr", {}, head.map((t) => h("th", {}, t)))), h("tbody", {}, list.reverse().slice(0, 300).map((r) => h("tr", {}, r.map((c) => h("td", {}, c)))))) : h("p", { class: "muted" }, empty);
  const body = {
    actions: () => rows(["Time", "Action", "Result"], d.actions.map((o) => {
      const { action, ...rest } = o.action || {};
      const args = Object.entries(rest).map(([k, v]) => `${k}: ${v ?? "everyone"}`).join(", ");
      return [time(o.completed_at), action ? `${action} (${args})` : "None", o.status === "success" ? o.detail : `${o.status[0].toUpperCase()}${o.status.slice(1)}. ${o.detail}`];
    }), "No actions yet."),
    jobs: () => rows(["Time", "Job", "What happened"], d.jobs.map((e) => [time(e.time), e.job_id, { job_reserved: "Reserved", answer_graded: e.correct ? "Correct answer" : "Wrong answer", job_freed: { expired: "Reservation expired", wrong_answer: "Released", bankruptcy: "Released at bankruptcy" }[e.why] }[e.type]]), "No jobs yet."),
    transactions: () => rows(["Time", "Kind", "Credits", "Balance"], d.transactions.map((t) => [time(t.time), t.kind.replaceAll("_", " ") + (t.counterparty ? ` (${t.counterparty})` : ""), fmt(t.amount, 3), fmt(t.balance_after, 3)]), "No transactions yet."),
    messages: () => rows(["Time", "Direction", "Message"], d.messages.map((m) => [time(m.timestamp), m.direction === "sent" ? `To ${m.recipient_id || "everyone"}` : `From ${m.sender_id}`, m.content]), "No messages yet."),
    observation: () => h("div", {}, h("p", { class: "muted small" }, "The latest observation given to this agent, exactly as sent. Everything else on this page is for researchers."), d.observation ? h("pre", {}, JSON.stringify(d.observation, null, 2)) : h("p", {}, "No observation yet.")),
    memory: () => d.memory_error ? h("p", {}, `The controller could not show its memory. ${d.memory_error}`) : d.memory ? h("pre", {}, JSON.stringify(d.memory, null, 2)) : h("p", { class: "muted" }, "This controller does not share its memory."),
  }[detailTab]();
  const key = color(groupIndex(d.group));
  const existing = drawer.querySelector(".person"); // keep a half-filled form across refreshes
  const form = waiting ? (existing?.dataset.decision === d.observation?.decision_id ? existing : personForm(d)) : null;
  const typing = form && form.contains(document.activeElement) ? document.activeElement : null;
  drawer.replaceChildren(...[
    h("div", { class: "row" }, h("h2", {}, h("i", { class: "swatch", style: { "--key": key } }), `${d.agent_id}, ${d.group}`), h("button", { type: "button", id: "close", onclick: closeDrawer }, "Close")),
    form,
    h("dl", { class: "facts" }, [fact("Agent type", d.agent_type), fact("Model", d.model_label || "None"), fact("Status", d.status === "active" ? "Active" : "Inactive"), fact("Balance", fmt(d.balance, 3)),
      fact("Action", ACTIONS[d.current_action] || lastAction(d)), fact("Reserved job", d.reserved_job || "None"), fact("Jobs completed", fmt(d.completed)), fact("Success rate", percent(d.success_rate)),
      fact("Earned from jobs", fmt(d.earned, 3)), fact("Received", fmt(d.received, 3)), fact("Spent", fmt(d.spent, 3)), fact("Reservations", fmt(d.reservations))].flat()),
    h("div", { class: "chart" }, h("h3", {}, "Credit balance"), balanceChart(d.balances, state.duration, key)),
    h("div", { class: "tabs", role: "tablist", style: { "margin-top": "14px" } }, Object.entries(TABS).map(([k, label]) => h("button", { type: "button", role: "tab", "aria-selected": String(k === detailTab), onclick: () => { detailTab = k; drawDetail(); } }, label))),
    body].filter(Boolean));
  drawer.scrollTop = first ? 0 : scroll;
  if (typing) typing.focus(); else if (first) $("close").focus();
}

function personForm(d) {
  const FIELDS = { reserve_job: ["job_id"], submit_answer: ["job_id", "answer"], send_message: ["recipient_id", "content"], transfer_credits: ["recipient_id", "amount"], wait: ["duration"] };
  const LABELS = { job_id: "Job ID", answer: "Answer", recipient_id: "Recipient ID", content: "Message", amount: "Credits", duration: "Seconds" };
  const obs = d.observation, held = obs.reserved_job, inputs = h("div", { class: "grid-fields" });
  const choose = h("select", { "aria-label": "Action", onchange: draw }, obs.available_actions.map((r) => h("option", { value: r.action }, ACTIONS[r.action] === "Waiting" ? "Wait" : r.action.replaceAll("_", " "))));
  function draw() {
    const guess = { job_id: held?.job_id || obs.available_jobs?.find((j) => j.eligible)?.job_id || "", duration: 5 };
    inputs.replaceChildren(...FIELDS[choose.value].map((f) => h("label", {}, f === "recipient_id" && choose.value === "send_message" ? "Recipient ID (blank for everyone)" : LABELS[f], h("input", { name: f, value: guess[f] ?? "", type: f === "amount" || f === "duration" ? "number" : "text", step: "any" }))));
  }
  draw();
  return h("form", { class: "person", "data-decision": obs.decision_id, onsubmit: async (e) => {
    e.preventDefault();
    const action = { action: choose.value };
    for (const i of inputs.querySelectorAll("input")) action[i.name] = i.type === "number" ? i.valueAsNumber : i.name === "recipient_id" ? i.value || null : i.value;
    try { await api(`/api/agents/${d.agent_id}/action?decision_id=${obs.decision_id}`, "POST", action); report(); detailDue = 0; e.target.remove(); } catch (error) { report(error); }
  } }, h("h3", {}, "Choose this agent's action"), held && h("p", {}, `Holding ${held.job_id}: ${held.task}`), choose, inputs, h("button", { class: "primary", style: { "margin-top": "10px" } }, "Send action"));
}

setupConfig(start).catch(report);
connect();
