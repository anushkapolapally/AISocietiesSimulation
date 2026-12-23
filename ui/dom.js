// Small helpers. Text always goes in as text nodes, never as HTML.
export function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "style") for (const [k, v] of Object.entries(value)) node.style.setProperty(k, v);
    else if (key === "value" || key === "checked") node[key] = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

export async function api(path, method = "GET", body) {
  const response = await fetch(path, {
    method, headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : `The server answered ${response.status}.`);
  return data;
}

export const fmt = (value, digits = 1) =>
  value === null || value === undefined ? "None" : Number(value).toLocaleString("en-US", { maximumFractionDigits: digits });
export const percent = (value) => (value === null || value === undefined ? "No answers" : `${Math.round(value * 100)}%`);
export const color = (index) => `var(--s${index >= 0 && index < 8 ? index + 1 : 0})`;

const notice = document.getElementById("notice");
export function report(error) {
  notice.textContent = error ? error.message || String(error) : "";
  notice.hidden = !error;
}

const tip = document.getElementById("tip");
export function showTip(event, text) {
  tip.textContent = text;
  tip.hidden = false;
  const box = tip.getBoundingClientRect();
  tip.style.left = `${Math.min(event.clientX + 14, innerWidth - box.width - 8)}px`;
  tip.style.top = `${Math.max(8, event.clientY - box.height - 12)}px`;
}
export const hideTip = () => { tip.hidden = true; };
