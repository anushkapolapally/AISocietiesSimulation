// Charts for the simulation view. Color always identifies the agent group.
import { color, fmt, h, hideTip, percent, showTip } from "./dom.js";

const NS = "http://www.w3.org/2000/svg";
const W = 400, H = 210, M = { l: 46, r: 12, t: 10, b: 32 };

function s(tag, attrs, ...children) {
  const node = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) k === "style" ? (node.style.cssText = v) : node.setAttribute(k, v);
  node.append(...children);
  return node;
}

function ticks(max, count = 4) {
  if (!(max > 0)) max = 1;
  const raw = max / count, power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((m) => m * power).find((v) => v >= raw);
  return Array.from({ length: Math.ceil(max / step - 1e-9) + 1 }, (_, i) => i * step);
}

function frame(yMax, xTicks, xLabel, title) {
  const ys = ticks(yMax), top = ys.at(-1);
  const y = (v) => H - M.b - (v / top) * (H - M.t - M.b);
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": title });
  for (const v of ys) {
    svg.append(s("line", { x1: M.l, x2: W - M.r, y1: y(v), y2: y(v), class: "gridline" }),
      s("text", { x: M.l - 6, y: y(v) + 4, "text-anchor": "end" }, fmt(v, 2)));
  }
  for (const [px, label] of xTicks) svg.append(s("text", { x: px, y: H - M.b + 15, "text-anchor": "middle" }, label));
  svg.append(s("text", { x: (M.l + W - M.r) / 2, y: H - 2, "text-anchor": "middle" }, xLabel));
  return { svg, y };
}

function table(head, rows) {
  const cell = (tag) => (v, i) => h(tag, { class: i ? "n" : null }, String(v));
  return h("details", {}, h("summary", {}, "Show data"),
    h("div", {}, h("table", {}, h("thead", {}, h("tr", {}, head.map(cell("th")))), h("tbody", {}, rows.map((r) => h("tr", {}, r.map(cell("td"))))))));
}

const sampled = (list, n = 12) => list.filter((_, i) => i === list.length - 1 || i % Math.max(1, Math.ceil(list.length / n)) === 0);

/** Lines over simulated time. series: [{name, key, values, faint}] */
function lines(title, times, series, duration, { step = false, unit = "" } = {}) {
  const x = (t) => M.l + (t / duration) * (W - M.l - M.r);
  const max = Math.max(1, ...series.flatMap((l) => l.values));
  const { svg, y } = frame(max, ticks(duration).filter((t) => t <= duration).map((t) => [x(t), fmt(t, 0)]), "Simulated seconds", title);
  const paths = series.map((line) => {
    const d = line.values.map((v, i) => (i ? (step ? `H${x(times[i]).toFixed(1)}V` : `L${x(times[i]).toFixed(1)} `) : `M${x(times[i]).toFixed(1)} `) + y(v).toFixed(1)).join("");
    const path = s("path", { d, fill: "none", "stroke-width": 2, "stroke-linejoin": "round", style: `stroke:${line.key};opacity:${line.faint ? 0.45 : 1}` });
    svg.append(path);
    return path;
  });
  const hair = s("line", { y1: M.t, y2: H - M.b, class: "hair", visibility: "hidden" });
  svg.append(hair);
  svg.addEventListener("pointermove", (event) => {
    const box = svg.getBoundingClientRect(), px = ((event.clientX - box.left) / box.width) * W, py = ((event.clientY - box.top) / box.height) * H;
    const t = ((px - M.l) / (W - M.l - M.r)) * duration;
    if (!times.length || t < 0) return;
    const i = times.reduce((best, v, k) => (Math.abs(v - t) < Math.abs(times[best] - t) ? k : best), 0);
    hair.setAttribute("x1", x(times[i])); hair.setAttribute("x2", x(times[i])); hair.setAttribute("visibility", "visible");
    let shown = series;
    if (series.some((l) => l.faint)) {
      const near = series.reduce((best, l, k) => (Math.abs(y(l.values[i]) - py) < Math.abs(y(series[best].values[i]) - py) ? k : best), 0);
      paths.forEach((p, k) => { p.style.opacity = k === near ? 1 : 0.18; });
      shown = [series[near]];
    }
    showTip(event, `${fmt(times[i])} s\n` + shown.map((l) => `${l.name}: ${fmt(l.values[i])}${unit}`).join("\n"));
  });
  svg.addEventListener("pointerleave", () => {
    hideTip(); hair.setAttribute("visibility", "hidden");
    paths.forEach((p, k) => { p.style.opacity = series[k].faint ? 0.45 : 1; });
  });
  return svg;
}

function histogram(title, balances) {
  const edges = ticks(Math.max(1, ...balances), 9), width = edges[1];
  const bins = edges.slice(0, -1).map((low) => balances.filter((b) => b >= low && (b < low + width || (low === edges.at(-2) && b === low + width))).length);
  const slot = (W - M.l - M.r) / bins.length, bar = Math.min(24, slot - 2);
  const every = Math.ceil(edges.length / 8);
  const { svg, y } = frame(Math.max(4, ...bins), edges.flatMap((e, i) => (i % every ? [] : [[M.l + i * slot, fmt(e)]])), "Balance in credits", title);
  bins.forEach((n, i) => {
    const px = M.l + i * slot, top = y(n), r = Math.min(4, H - M.b - top), left = px + (slot - bar) / 2;
    if (n) svg.append(s("path", { d: `M${left} ${H - M.b}V${top + r}q0 ${-r} ${r} ${-r}h${bar - 2 * r}q${r} 0 ${r} ${r}V${H - M.b}z`, style: "fill:var(--accent)" }));
    const hit = s("rect", { x: px, y: M.t, width: slot, height: H - M.t - M.b, fill: "transparent" });
    hit.addEventListener("pointermove", (e) => showTip(e, `${fmt(edges[i])} to ${fmt(edges[i] + width)} credits\n${n} ${n === 1 ? "agent" : "agents"}`));
    hit.addEventListener("pointerleave", hideTip);
    svg.append(hit);
  });
  return { svg, rows: bins.map((n, i) => [`${fmt(edges[i])} to ${fmt(edges[i] + width)}`, n]) };
}

/** Horizontal bars, one per group, for each measure on its own scale. */
function bars(groups, measures) {
  return measures.map(({ label, get, show, max }) => {
    const values = groups.map(get), top = max || Math.max(...values.map((v) => v || 0)) || 1, rowH = 24;
    const svg = s("svg", { viewBox: `0 0 ${W} ${groups.length * rowH}`, role: "img", "aria-label": label });
    groups.forEach((g, i) => {
      const v = values[i] || 0, w = (v / top) * (W - 200), y = i * rowH + 5, r = Math.min(4, w / 2);
      const name = g.group.length > 16 ? `${g.group.slice(0, 15)}…` : g.group;
      const row = s("g", {}, s("rect", { x: 0, y: i * rowH, width: W, height: rowH, fill: "transparent" }), s("text", { x: 0, y: y + 11 }, name));
      if (w > 0) row.append(s("path", { d: `M112 ${y}h${w - r}q${r} 0 ${r} ${r}v${14 - 2 * r}q0 ${r} ${-r} ${r}h${r - w}z`, style: `fill:${color(i)}` }));
      row.append(s("text", { x: 112 + w + 6, y: y + 11, class: "v" }, show(values[i])));
      row.addEventListener("pointermove", (e) => showTip(e, `${g.group}\n${label}: ${show(values[i])}`));
      row.addEventListener("pointerleave", hideTip);
      svg.append(row);
    });
    return h("div", { class: "bars" }, h("h4", {}, label), svg);
  });
}

const TITLES = {
  wealth: "Agent wealth over time", spread: "Wealth distribution now", mean: "Mean wealth by agent type",
  active: "Active agents over time", jobs: "Jobs by agent type", success: "Job success rate",
  inference: "Inference latency and cost",
};

export function chartPanels() {
  return Object.entries(TITLES).map(([id, title]) =>
    h("section", { class: "panel chart", id: `chart-${id}` }, h("h2", {}, title), h("div", { class: "body" })));
}

const legend = (groups) => h("div", { class: "legend" }, groups.map((g, i) => h("span", {}, h("i", { class: "swatch", style: { "--key": color(i) } }), g.group)));

export function drawCharts(data, state) {
  const { series, groups, agents } = data, times = series.map((p) => p.time), duration = state.duration;
  const index = Object.fromEntries(groups.map((g, i) => [g.group, i]));
  const put = (id, build) => {
    const panel = document.getElementById(`chart-${id}`);
    if (!panel || panel.matches(":hover") && panel.dataset.run === String(state.run_id) && !state.finished) return;
    const open = panel.querySelector("details")?.open;
    panel.dataset.run = state.run_id;
    panel.querySelector(".body").replaceChildren(...build().flat());
    if (open) panel.querySelector("details").open = true;
  };
  const last = series.at(-1) || { balances: [] };
  put("wealth", () => [legend(groups), lines(TITLES.wealth, times, agents.map((a, k) => ({
    name: `${a.agent_id} (${a.group})`, key: color(index[a.group]), faint: true, values: series.map((p) => p.balances[k]),
  })), duration), table(["Agent", "Type", "Balance"], agents.map((a, k) => [a.agent_id, a.group, fmt(last.balances[k], 3)]))]);
  put("spread", () => {
    const { svg, rows } = histogram(TITLES.spread, last.balances);
    return [h("p", { class: "muted small" }, "Agents in each balance range."), svg, table(["Credits", "Agents"], rows)];
  });
  const live = groups.filter((g) => g.agents);
  const means = live.map((g) => {
    const members = agents.flatMap((a, k) => (a.group === g.group ? [k] : []));
    return { name: g.group, key: color(index[g.group]), values: series.map((p) => members.reduce((t, k) => t + p.balances[k], 0) / members.length) };
  });
  put("mean", () => [legend(groups), lines(TITLES.mean, times, means, duration),
    table(["Second", ...means.map((m) => m.name)], sampled(times.map((t, i) => [fmt(t), ...means.map((m) => fmt(m.values[i]))])))]);
  put("active", () => [h("p", { class: "muted small" }, `Out of ${agents.length}.`), lines(TITLES.active, times,
    [{ name: "Active", key: "var(--accent)", values: series.map((p) => p.active) }], duration, { step: true }),
    table(["Second", "Active"], sampled(series.map((p) => [fmt(p.time), p.active])))]);
  put("jobs", () => [...bars(groups, [
    { label: "Reserved", get: (g) => g.reservations, show: (v) => fmt(v, 0) },
    { label: "Completed", get: (g) => g.completed, show: (v) => fmt(v, 0) },
  ]), table(["Type", "Reserved", "Answered", "Completed"], groups.map((g) => [g.group, g.reservations, g.answers, g.completed]))]);
  put("success", () => [h("p", { class: "muted small" }, "Correct answers as a share of answers submitted."),
    ...bars(groups, [{ label: "Success rate", get: (g) => g.success_rate, show: percent, max: 1 }]),
    table(["Type", "Correct", "Answered", "Rate"], groups.map((g) => [g.group, g.completed, g.answers, percent(g.success_rate)]))]);
  put("inference", () => [
    state.mode === "equal_turn" ? h("p", { class: "muted small" }, "Equal-turn mode gives decisions no simulated latency.") : "",
    ...bars(groups, [
      { label: "Mean simulated latency per decision", get: (g) => g.mean_simulated_latency_s, show: (v) => `${fmt(v, 2)} s` },
      { label: "Mean measured latency per decision", get: (g) => g.mean_measured_latency_s, show: (v) => (v >= 0.1 ? `${fmt(v, 2)} s` : `${fmt(v * 1000, 3)} ms`) },
      { label: "Inference charges", get: (g) => g.inference_charges, show: (v) => `${fmt(v)} credits` },
    ]),
    table(["Type", "Decisions", "Input tokens", "Output tokens", "Charges (credits)", "Real cost (USD)"],
      groups.map((g) => [g.group, g.decisions, g.input_tokens, g.output_tokens, fmt(g.inference_charges, 3), fmt(g.inference_cost_usd, 4)]))]);
}

export function balanceChart(points, duration, key) {
  return lines("Credit balance history", points.map((p) => p[0]), [{ name: "Balance", key, values: points.map((p) => p[1]) }], duration);
}
