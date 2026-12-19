"use strict";
const $ = id => document.getElementById(id);
const phases = ["P0","P1","P2","P3","P4","P5","P6","P7","P8","P9","J","P10"];
const names = ["Baseline","Service","Data","Trading","Charts","Strategies","Investing","Agent","Learning","Reliability","Journal","Broker"];
const stages = ["ready","planned","active","blocked","failed","implemented","review","merged","verified","gated"];
const date = new Intl.DateTimeFormat("en-IN", {
  timeZone:"Asia/Kolkata", day:"numeric", month:"short", hour:"2-digit", minute:"2-digit", hour12:true,
});
const time = at => date.format(new Date(at)) + " IST";
const label = x => x[0].toUpperCase() + x.slice(1);
const group = t => t.id.split("-")[0];
const title = p => names[phases.indexOf(p)] || p;
let state, tasks = [], phase = "", selected = "", view = "queue", busy = false;
function node(tag, text = "", cls = "") {
  const el = document.createElement(tag);
  el.className = cls;
  el.textContent = text;
  return el;
}
function badge(t) {
  return node("span",label(t.status),"badge " + t.status);
}
function github(label, path) {
  const a = node("a", label);
  a.href = "https://github.com/uvelan/TradeForge/" + path;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  return a;
}
function deliveryLinks(t) {
  const row = node("div","","deliveryLinks");
  if (t.pr && /^[1-9][0-9]*$/.test(t.pr)) row.append(github("PR #" + t.pr, "pull/" + t.pr));
  for (const k of ["head","merge"]) {
    if (/^[0-9a-f]{40}$/.test(t[k])) {
      row.append(github(label(k) + " " + t[k].slice(0,7), "commit/" + t[k]));
    }
  }
  if (row.childElementCount) $("detail").append(node("h3","Delivery"),row);
  if (t.ci) {
    const info = node("p");
    const run = t.ci.match(/https:\/\/github\.com\/uvelan\/TradeForge\/actions\/runs\/(\d+)$/);
    if (run) info.append(t.ci.slice(0,run.index),github("Run " + run[1], "actions/runs/" + run[1]));
    else info.textContent = t.ci;
    $("detail").append(node("h3","CI"),info);
  }
}
function selectTask(id) {
  selected = id;
  render();
  if (matchMedia("(max-width:790px)").matches) $("detail").scrollIntoView({block:"nearest"});
}
function taskLink(id, long = false) {
  const t = state.tasks[id];
  const el = node("button", long ? id + "   " + t.title : id, "link");
  el.title = t.title + " · " + label(t.status);
  el.setAttribute("aria-pressed", String(id === selected));
  el.onclick = () => selectTask(id);
  return el;
}
function totals() {
  const scope = tasks.filter(t=>t.status !== "gated");
  const n = scope.length;
  const blocks = [["Verified","verified"],["Merged","merged"],["Implemented","implemented"]];
  $("totals").replaceChildren();
  for (const [name,stage] of blocks) {
    const done = scope.filter(t => stages.indexOf(t.status) >= stages.indexOf(stage)).length;
    const metric = node("div","","metrics");
    metric.append(node("strong", n ? Math.round(100 * done/n) + "%" : "—"), node("b", name + " (" + done + "/" + n + ")"));
    $("totals").append(metric);
  }
  const right = node("div","","metrics");
  right.append(node("strong",String(tasks.length)),node("b","Tasks, " + (tasks.length - n) + " gated"));
  $("totals").append(right);
  $("phases").replaceChildren();
  for (const p of phases) {
    const members = tasks.filter(t=>group(t)===p);
    if (!members.length) continue;
    const btn = node("button",title(p),"phase");
    const bar = node("span");
    for (const t of members) bar.append(node("i","",t.status));
    btn.append(bar);
    btn.setAttribute("aria-pressed",String(phase===p));
    btn.title = p + " · " + members.map(t=>t.id + " " + t.status).join(", ");
    btn.onclick = () => {
      phase = phase === p ? "" : p;
      changeView("queue");
    };
    $("phases").append(btn);
  }
}
function list() {
  const term = $("search").value.trim().toLowerCase();
  const rows = tasks.filter(t => (!phase || group(t)===phase)
    && (!$("status").value || $("status").value===t.status)
    && [t.id, t.title, t.owner, t.acceptance, title(group(t))].join(" ").toLowerCase().includes(term));
  $("tasks").replaceChildren();
  $("queueCount").textContent = rows.length + " of " + tasks.length + " tasks";
  if (!rows.some(t=>t.id===selected)) selected = rows[0]?.id || "";
  if (!rows.length) $("tasks").append(node("p","No matches. Reset the filters to see all tasks.","empty"));
  for (const t of rows) {
    const row = node("button","","row");
    row.dataset.task = t.id;
    row.setAttribute("aria-pressed",String(selected===t.id));
    row.append(node("span",t.id,"key"),node("span",t.title),badge(t),node("span",t.owner || "—","sub"));
    row.onclick = () => selectTask(t.id);
    $("tasks").append(row);
  }
}
function details() {
  const box=$("detail"), t=state.tasks[selected];
  box.replaceChildren();
  if (!t) { box.append(node("p","Choose a task to inspect its acceptance criteria.")); return; }
  const cap = node("div","","cap");
  cap.append(node("b",t.id + "   /   " + title(group(t)),"key"),badge(t));
  box.append(cap, node("h2",t.title),node("p", t.owner || "Unassigned"));
  box.append(node("h3","Acceptance evidence"),node("p",t.acceptance));
  if (t.status === "gated") box.append(node("p","Separate broker authorization required.","note"));
  else if (t.blocker) box.append(node("p",t.blocker,"note"));
  else if (t.status === "ready") box.append(node("p","Ready to start. All prerequisites are satisfied.","note"));
  for (const [name,ids] of [["Depends on",t.needs],["Unlocks",tasks.filter(x=>x.needs.includes(t.id)).map(x=>x.id)]]) {
    if (!ids.length) continue;
    box.append(node("h3",name));
    for (const id of ids) {
      const link = taskLink(id);
      link.onclick = () => {reset(); selectTask(id);};
      box.append(link);
    }
  }
  deliveryLinks(t);
  for (const field of ["tests","review","evidence","branch","model"]) {
    if (t[field]) box.append(node("h3",label(field)),node("p",t[field]));
  }
  if (t.updated) box.append(node("p","Updated " + time(t.updated),"note"));
}
function graph() {
  const t = state.tasks[selected];
  const box=$("graph");
  box.className="flow";
  box.replaceChildren();
  const next=tasks.filter(x=>x.needs.includes(t.id));
  for (const [name,ids] of [["Prerequisites",t.needs],["↓  Selected task",[t.id]],["↓  Dependent tasks",next.map(x=>x.id)]]) {
    box.append(node("h3",name));
    if (!ids.length) box.append(node("p","None","hint"));
    for (const id of ids) box.append(taskLink(id,true));
  }
}
function history() {
  $("history").replaceChildren(node("h2","Checkpoint history"));
  for (const e of state.history) {
    const event = node("div","","event");
    event.append(node("strong",e.task ? e.task + " · " + label(e.status) : "Roadmap imported"),node("span","Checkpoint " + e.revision + " · " + time(e.at)));
    if (e.task) event.append(taskLink(e.task));
    $("history").append(event);
  }
}
function render(){
  if (!state) return;
  const active = document.activeElement;
  const keep = active.dataset.task;
  const phaseIndex = Array.from($("phases").children).indexOf(active);
  totals();
  if (view === "queue") list();
  else {
    if (!selected) selected = tasks[0].id;
    if (view === "graph") graph();
    else history();
  }
  details();
  if (keep) document.querySelector('[data-task="'+keep+'"]')?.focus({preventScroll:true});
  if (phaseIndex >= 0) $("phases").children[phaseIndex]?.focus({preventScroll:true});
}
function changeView(next) {
  view=next;
  document.querySelectorAll("[data-view]").forEach(b=>{
    b.setAttribute("aria-pressed",String(b.dataset.view===view));
    $(b.dataset.view).hidden=b.dataset.view!==view;
  });
  $("queueCount").hidden=view!=="queue";
  render();
}
function reset() {
  phase="";
  $("search").value=$("status").value="";
  render();
}
async function refresh(){
  if (busy) return;
  busy=true;
  try {
    const resp = await fetch("/status.json",{cache:"no-store",signal:AbortSignal.timeout(6000)});
    if (!resp.ok) throw Error();
    const data = await resp.json();
    const changed = !state || state.revision!==data.revision;
    state=data;
    tasks=Object.values(data.tasks);
    if (!selected && !$("search").value && !$("status").value && !phase) {
      selected = tasks.find(t=>["active","implemented","review","merged","failed","blocked"].includes(t.status))?.id
        || tasks.find(t=>t.status==="ready")?.id || "";
    }
    $("repo").textContent = data.checkout.branch + "  /  " + data.checkout.sha.slice(0,7);
    $("stamp").textContent = "Checkpoint " + data.revision + " · " + time(data.at);
    const warnings=[];
    if (data.drift) warnings.push("Roadmap inputs changed. Reconcile the ledger before continuing.");
    if (data.checkout.sha !== data.baseline.sha) warnings.push("Checkout changed since initialization. Recheck branch and CI evidence.");
    if (Date.now()-Date.parse(data.at)>600000) warnings.push("No checkpoint in the last 10 minutes. Showing the last saved state.");
    $("warning").textContent=warnings.join(" ");
    $("warning").hidden=!warnings.length;
    $("connection").textContent="Connected";
    $("connection").className="ok";
    if(changed) render();
  } catch {
    $("connection").textContent="Offline";
    $("connection").className="error";
    $("warning").textContent="Could not refresh the ledger. Check the local server. Retrying in 30 seconds.";
    $("warning").hidden=false;
  } finally {busy=false;}
}
$("status").add(new Option("All statuses",""));
for (const key of stages) $("status").add(new Option(label(key),key));
$("search").oninput=render;
$("status").onchange=render;
$("clear").onclick=reset;
$("reload").onclick=refresh;
document.querySelectorAll("[data-view]").forEach(b=>b.onclick=()=>changeView(b.dataset.view));
document.documentElement.classList.toggle("light",localStorage.getItem("tf-delivery-theme")==="light");
$("theme").onclick=()=>{
  const light=document.documentElement.classList.toggle("light");
  localStorage.setItem("tf-delivery-theme",light?"light":"dark");
};
refresh();
setInterval(refresh,30000);
