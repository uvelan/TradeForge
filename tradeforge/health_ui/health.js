const byId = id => document.getElementById(id);
const local = new Intl.DateTimeFormat("en-GB", {
  timeZone:"Asia/Kolkata", day:"2-digit", month:"short", year:"numeric",
  hour:"2-digit", minute:"2-digit", second:"2-digit", hourCycle:"h23",
});
const when = value => value ? local.format(new Date(value)) : "Unknown";
const size = value => value == null ? "Unknown" : (value / 1073741824).toFixed(2) + " GiB";
const duration = value => value == null ? "Unknown" : (value / 1000).toFixed(1) + " s";
function el(tag, text="", cls="") {
  const element = document.createElement(tag);
  element.textContent = text;
  if (cls) element.className = cls;
  return element;
}

function venue(scope, rows) {
  const row = rows.find(r => r.scope === scope);
  const box = el("div", "", "venue");
  const state = el("span");
  box.dataset.state = row?.state || "UNKNOWN";
  state.append(el("b", row ? row.state : "No report"));
  if (row) state.append(el("small", row.title));
  const detail = row ? "Queue " + (row.queue_depth ?? "unknown") + " · Lag " + duration(row.lag_ms) +
    " · Data age " + duration(row.data_age_ms) : "Waiting for a current venue heartbeat";
  box.append(el("strong", scope), state, el("span", detail));
  return box;
}

let historyRows = [], selected;
const key = row => [row.scope, row.code, row.at].join("/");
function displayInbox() {
  const filter = byId("filter").value;
  const rows = historyRows.filter(r => filter === "all" ||
    (filter === "warnings" ? r.state === "DEGRADED" : ["FX","NSE","BSE"].includes(r.scope)));
  const list = byId("events"), detail = byId("detail");
  const focused = document.activeElement?.dataset.id;
  const scroll = list.scrollTop;
  const active = rows.find(r => key(r) === selected) || rows[0];
  selected = active && key(active);
  list.replaceChildren();
  if (!active) {
    list.append(el("p", "No matching transitions in recent history.", "empty"));
    detail.replaceChildren(el("h3", "Waiting for events"),
      el("p", "The watchdog records changes even when this page is closed."));
    return;
  }
  for (const row of rows) {
    const button = el("button", "", "event");
    button.dataset.state = row.state;
    button.dataset.id = key(row);
    button.setAttribute("aria-pressed", String(key(row) === selected));
    const title = el("span");
    title.append(el("small", row.scope + " · " + row.state, "scope"), el("b", row.title));
    button.append(title, el("time", when(row.at)));
    button.onclick = () => { selected = key(row); displayInbox(); };
    list.append(button);
    if (key(row) === focused) button.focus({preventScroll:true});
  }
  list.scrollTop = scroll;
  detail.replaceChildren(el("time", when(active.at) + " IST"), el("h3", active.scope + " · " + active.title),
    el("code", active.code), el("p", active.action));
  if (active.next_retry) detail.append(el("p", "Retry scheduled for " + when(active.next_retry) + " IST"));
}

function render(data) {
  const service = byId("service");
  service.textContent = data.service.title;
  service.dataset.state = data.service.state;
  byId("intent").textContent = "Operator intent · " + data.intent;
  byId("overview").textContent = data.service.action + (data.service.next_retry ?
    " Next retry at " + when(data.service.next_retry) + " IST." : "");
  byId("updated").textContent = "Updated " + when(data.at) + " IST";
  const metrics = data.metrics;
  const heartbeat = data.heartbeat ? duration(Math.max(0,Date.parse(data.at) - Date.parse(data.heartbeat))) + " ago" : "Unknown";
  const cells = [
    ["Watchdog heartbeat",heartbeat], ["Disk free", size(metrics.free_bytes)], ["RAM available",size(metrics.available_bytes)],
    ["Windows session",metrics.desktop === null ? "Unknown" : metrics.desktop ? "Active" : "Disconnected"],
    ["Managed jobs",data.jobs === "local only" ? "Local only" : data.jobs === "disabled" ? "Disabled" : "Unknown"]
  ];
  byId("metrics").replaceChildren(...cells.map(([label, value]) => {
    const cell = el("div");
    cell.append(el("dt", label), el("dd", value));
    return cell;
  }));
  byId("issues").replaceChildren(...data.issues.filter(i =>
    !(i.scope === "Service" && i.code === data.service.code)).map(i => {
      const block = el("div","","issue");
      block.append(el("h3", i.scope + " · " + i.title), el("p", i.action));
      return block;
    }));
  byId("venues").replaceChildren(...["FX","NSE","BSE"].map(v => venue(v,data.venues)));
  if (JSON.stringify(data.history) !== JSON.stringify(historyRows) || !byId("events").childElementCount) {
    historyRows = data.history;
    displayInbox();
  }
}

let reading = false;
async function refresh() {
  if (reading) return;
  reading = true;
  try {
    const res = await fetch("/status.json", {cache:"no-store",signal:AbortSignal.timeout(4000)});
    if (!res.ok) throw Error();
    render(await res.json());
    byId("offline").hidden = true;
  } catch {
    byId("offline").hidden = false;
    byId("service").textContent = "Last known status only";
    byId("service").dataset.state = "DEGRADED";
  } finally {
    reading = false;
  }
}
byId("filter").onchange = () => { selected = undefined; displayInbox(); };
byId("refresh").onclick = refresh;
refresh();
setInterval(refresh, 5000);
