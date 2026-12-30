import { useEffect, useState, type ReactNode } from "react"
import { Activity, ChartCandlestick, ChevronRight, CircleAlert, Clock3, Database, FileClock,
  FlaskConical, GitCompareArrows, LockKeyhole, ShieldAlert, ShieldCheck } from "lucide-react"
import { parents, readReport, type Evidence, type Row } from "./schema"
import "./report.css"

type Amount = number | null
const unknown = "Unknown"
const value = (n: Amount) => n === null ? unknown : n.toLocaleString("en-US")
const amount = (cents: Amount) => cents === null ? unknown :
  (cents / 100).toLocaleString("en-US", {style:"currency",currency:"USD"})
const words = (s: string) => s[0].toUpperCase() + s.slice(1).toLowerCase().replaceAll("_", " ")
const elapsed = (n: Amount) => n === null ? unknown : n < 1000 ? value(n) + " ms" :
  n < 60000 ? (n/1000).toFixed(3).replace(/\.?0+$/,"") + " s" :
  Math.floor(n/60000) + "m " + Math.floor((n%60000)/1000) + "s"
const ist = new Intl.DateTimeFormat("en-GB", {timeZone:"Asia/Kolkata", day:"2-digit", month:"short",year:"numeric",
  hour:"2-digit",minute:"2-digit",second:"2-digit",hourCycle:"h23"})
const timestamp = (ms: Amount) => ms === null ? unknown : ist.format(ms) + " IST"

function Facts({items}: {items:[string,ReactNode][]}) {
  return <dl>{items.map(([term,desc])=><div key={term}><dt>{term}</dt><dd>{desc}</dd></div>)}</dl>
}

function Warning({data}: {data: Evidence}) {
  const blocked = data.pools.filter(p=>["expired","revoked"].includes(p.reduction))
  const unpriced = data.pools.some(p=>(p.unpriced ?? 0)>0)
  const stale = data.health.projection_stale
  const title = blocked.length ? (blocked.every(p=>p.reduction==="expired") ? "Reduction authority expired" :
    "Reduction authority blocked") : unpriced ? "Unpriced positions" : stale ? "Stale projection" :
    data.pools.some(p=>p.reduction==="unknown") ? "Reduction authority unknown" : "Protection snapshot"
  return <div className="v31-diagnosis">
    <ShieldAlert size={30} aria-hidden/>
    <div><h1>{title}</h1><p>{blocked.length ?
      blocked.map(p=>p.family).join(" and ") + " cannot reduce exposure without renewed authority. Check outstanding exits." :
      "Inspect the recorded exposure and permissions for each pool."}</p></div>
    <div className="v31-verification"><span>{stale === null ? "Projection status unknown" :
      stale ? "Stale projection" : "Recorded projection"}</span>
      <small>Last verified</small><b>{timestamp(data.health.last_verified_ms)}</b></div>
  </div>
}

function Health({health:h}: {health: Evidence["health"]}) {
  const checks: [string, Amount][] = [["Service heartbeat",h.service_age_ms],["Provider contact",h.provider_age_ms],
    ["Market tick",h.tick_age_ms],["Recorder",h.recorder_age_ms],["Observer",h.observer_age_ms]]
  return <section className="v31-side">
    <h2><Activity/>Service and feed</h2>
    <p>Age at snapshot. The 5-second display warning is separate from venue quote limits.</p>
    <ul>{checks.map(([name,age])=>{
      const stale = age !== null && age >= 5000
      return <li key={name}>
        <span>{name}</span><span className="v31-meter" aria-hidden>
          {age !== null && <i style={{width:Math.min(100,age/50)+"%"}} className={stale?"v31-warn":""}/>}</span>
        <span className={stale?"v31-warn":""}>{stale && "Stale "}<b>{elapsed(age)}</b></span>
      </li>
    })}</ul>
    <h3>Recorder evidence</h3>
    <Facts items={[
      ["Cursor",value(h.cursor)],["Generation",value(h.generation)],["Gaps",value(h.gaps)],
      ["Peer readiness",h.peers===null ? unknown : h.peers ? "Ready" : "Unavailable"],
      ["Incident logging delay",elapsed(h.incident_ms)],
    ]}/>
    {h.observer_age_ms !== null && h.observer_age_ms >= 5000 &&
      <p className="v31-note">A stale observer blocks new risk. Reductions need separate authority.</p>}
  </section>
}

function Inventory({pools}: {pools:Evidence["pools"]}) {
  return <section>
    <h2><Database/>Inventory by pool</h2>
    <table aria-label="Inventory by pool"><thead><tr>
      {["Pool","Open","Pending","Unpriced","Unsettled","Risk"].map(h=><th key={h} scope="col">{h}</th>)}
    </tr></thead>
      <tbody>{pools.map(p=><tr key={p.family}>
        <th scope="row">{p.family}<small>{words(p.state)}</small></th>
        <td data-label="Open">{value(p.open)}</td><td data-label="Pending">{value(p.pending)}</td>
        <td data-label="Unpriced" className={p.unpriced?"v31-warn":""}>{value(p.unpriced)}</td>
        <td data-label="Unsettled">{value(p.unsettled)}</td><td data-label="Risk">{amount(p.risk_cents)}</td>
      </tr>)}</tbody>
    </table>
    <div className="v31-split">{pools.map(p=><div key={p.family}>
      <h3>{p.family} permissions</h3>
      <Facts items={[
        ["Entry",words(p.entry)],["Reduction",<span className={["expired","revoked"].includes(p.reduction)?"v31-warn":""}>{words(p.reduction)}</span>],
        ["Authority left",elapsed(p.remaining_ms)],["Oldest exit",elapsed(p.oldest_exit_ms)],["Owner generation",value(p.owner)],
        ["Last mark",timestamp(p.last_mark_ms)],
      ]}/>
    </div>)}</div>
  </section>
}

function Settlement({data}: {data:Evidence}) {
  return <section>
    <h2><FileClock/>Settlement history</h2>
    <p>Later receipts leave the deadline report unchanged.</p>
    <table aria-label="Settlement history"><thead><tr>{["Window","Open","Pending","Unsettled","Closed","Recovered"]
      .map(h=><th scope="col" key={h}>{h}</th>)}</tr></thead>
      <tbody>{[data.deadline,data.settlement].map((b,i)=><tr key={i}>
        <th scope="row">{i ? (b.at_ms !== null && data.deadline.at_ms !== null && b.at_ms > data.deadline.at_ms ? "Post-window settlement":"Settlement") : "Deadline"}<small>{timestamp(b.at_ms)}</small></th>
        <td data-label="Open">{value(b.open)}</td><td data-label="Pending">{value(b.pending)}</td>
        <td data-label="Unsettled">{value(b.unsettled)}</td><td data-label="Closed">{value(b.closed)}</td>
        <td data-label="Recovered">{value(b.recovered)}</td>
      </tr>)}</tbody>
    </table>
    <details><summary>Report fingerprints</summary>
      <Facts items={[["Deadline",data.deadline.digest ?? unknown],["Settlement",data.settlement.digest ?? unknown]]}/>
    </details>
  </section>
}

function Sessions({windows}: {windows:Evidence["windows"]}) {
  return <section className="v31-windows">
    <details><summary>Session close and book returns</summary>
      <p>Each book has an independent balance. Unrecorded coverage remains unknown.</p>
      <div className="v31-split">{windows.map(w=><div key={w.family}>
        <h3>{w.family}</h3>
        <Facts items={[
          ["Started",timestamp(w.start_ms)],["Stopped",timestamp(w.stop_ms)],["Elapsed slots",value(w.slots)],
          ["Service gaps",value(w.service_missing)],["Feed gaps",value(w.feed_missing)],
          ["Market closures",value(w.closures)],["Closed trades",value(w.closed)],
        ]}/>
        <table aria-label={w.family+" book returns"}>
          <thead><tr><th scope="col">Book</th><th scope="col">Net USD</th></tr></thead>
          <tbody>{w.books.map(b=><tr key={b.name}><th scope="row">{b.name}</th>
            <td>{amount(b.net_cents)}</td></tr>)}</tbody>
        </table>
      </div>)}</div>
    </details>
  </section>
}

function Protection({data}: {data:Evidence}) {
  return <><Warning data={data}/><div className="v31-columns">
    <div><Inventory pools={data.pools}/><Settlement data={data}/></div>
    <Health health={data.health}/>
  </div><Sessions windows={data.windows}/></>
}

function Trace({row}: {row:Row}) {
  return <aside aria-label="Receipt details">
    <h3>{row.name} receipt</h3>
    <Facts items={[["Source family",row.family],["Legacy ID",row.legacy_id],["Scope",row.scope],
      ["Run",row.run ?? unknown],["Policy",row.policy ?? unknown],["Model",row.model ?? unknown],
      ["Receipt SHA-256",row.receipt]]}/>
  </aside>
}

function Comparison({data}: {data:Evidence}) {
  const [parent,setParent] = useState<typeof parents[number]>("P15")
  const [family,setFamily] = useState<Row["family"]>("V3")
  const [selected,setSelected] = useState<Row["legacy_id"]>("E")
  const example = data.examples.find(e=>e.parent===parent)!
  const rows = example.rows.filter(r=>r.family===family)
  const coverage = data.coverage
  return <>
    <div className="v31-overview"><div><h1>Parent comparison</h1>
      <p>Review and delivery times are measured from bar close.</p></div>
      <Facts items={[["Reviewed parents",value(coverage.reviewed)],["Decisions",value(coverage.decisions)],
        ["Assessed / expected",coverage.assessed===null || coverage.expected===null ? unknown :
          value(coverage.assessed)+" / "+value(coverage.expected)]]}/>
    </div>
    <section className="v31-comparison">
      <div className="v31-tools">
        <div role="group" aria-label="Parent">{parents.map(id=><button type="button" aria-pressed={id===parent}
          key={id} onClick={()=>setParent(id)}>{id}</button>)}</div>
        <div role="group" aria-label="Source family">{(["Original","V3"] as const).map(f=><button type="button"
          key={f} aria-pressed={family===f} onClick={()=>{setFamily(f);if(f==="Original" && selected==="J")setSelected("E")}}>{f}</button>)}</div>
      </div>
      <div className="v31-parent" aria-live="polite">
        <h2>{parent} <span>{family}</span></h2>
        <span><Clock3 size={16}/> {timestamp(example.close_ms)}</span>
        <span className={!example.facts_equal || !example.seq_equal ? "v31-warn":""}>
          {example.facts_equal?"Facts match":"Facts differ"} · {example.seq_equal?"Sequence matches":"Sequence differs"}</span>
      </div>
      <table aria-label="Policy comparison">
        <thead><tr>{["Policy","Review","Finished","Visible","Reservation","Outcome","Net USD"]
          .map(h=><th scope="col" key={h}>{h}</th>)}</tr></thead>
        <tbody>{rows.map(r=><tr key={r.legacy_id} className={r.legacy_id===selected?"v31-selected":""}>
          <th scope="row"><button type="button" aria-pressed={r.legacy_id===selected}
            onClick={()=>setSelected(r.legacy_id)}>{r.name}<ChevronRight size={16}/></button></th>
          <td data-label="Review">{words(r.vote)}</td>
          <td data-label="Finished"><b>{r.vote==="control" ? "Not required":elapsed(r.finish_ms)}</b></td>
          <td data-label="Visible" className={r.delivery==="unknown"?"v31-warn":""}>
            {r.delivery==="visible" ? elapsed(r.visible_ms) : words(r.delivery)}</td>
          <td data-label="Reservation">{words(r.link)}</td>
          <td data-label="Outcome"><span>{words(r.outcome)}{r.event_hint && <small>Event hint · {words(r.event_hint)}</small>}</span></td>
          <td data-label="Net USD" className={(r.net_cents??0)<0?"v31-loss":""}>
            {r.net_cents===null && r.link==="none" ? "No trade" : amount(r.net_cents)}</td>
        </tr>)}</tbody>
      </table>
      {rows.some(r=>r.event_hint) && <p>Event hints give context. They cannot establish the cause of a missed trade.</p>}
      {rows.some(r=>r.delivery==="unknown") && <p className="v31-note"><CircleAlert size={17}/>
        Delivery is unknown for some reviews. Completion alone cannot establish when the policy saw a vote. Hypothetical returns are unavailable.</p>}
      <Trace row={rows.find(r=>r.legacy_id===selected)!}/>
    </section>
  </>
}

function Research({research:r}: {research:Evidence["research"]}) {
  return <>
    <div className="v31-overview"><div><h1>Research evidence</h1>
      <p>Qualification and release eligibility are separate decisions.</p></div></div>
    <div className="v31-columns">
      <section><h2><FlaskConical/>Trial status</h2>
        <Facts items={[["Paired sessions",value(r.sessions)],["Settled opportunities",value(r.trades)],
          ["Holdout",words(r.holdout)],["Research verdict",words(r.verdict)],
          ["Release review",r.eligible===null?unknown:r.eligible?"Eligible":"Ineligible"]]}/>
      </section>
      <section><h2><Clock3/>Review resources</h2>
        <Facts items={[["Queue delay",elapsed(r.queue_ms)],["Service time",elapsed(r.service_ms)],
          ["Remaining budget (USD)",r.budget_micros===null?unknown:(r.budget_micros/1e6).toLocaleString("en-US",
            {style:"currency",currency:"USD",maximumFractionDigits:6})]]}/>
        <p>Research evidence grants no authority to change the paper desk.</p>
      </section>
    </div>
  </>
}

const pages = { Protection:ShieldCheck, Comparison:GitCompareArrows, Research:FlaskConical }

export default function Report() {
  const [page,setPage] = useState<keyof typeof pages>("Protection")
  const [data,setData] = useState<Evidence | null>()
  useEffect(()=>{
    const controller = new AbortController()
    const timeout = window.setTimeout(()=>{controller.abort();setData(null)},15000)
    const start = window.setTimeout(async()=>{
      try {
        const response = await fetch("/api/v31/report",{method:"GET",cache:"no-store",credentials:"omit",
          redirect:"error",signal:controller.signal})
        if (!response.ok) throw new Error()
        const result = readReport(await response.json())
        if (!controller.signal.aborted) setData(result)
      } catch {
        if (!controller.signal.aborted) setData(null)
      } finally { window.clearTimeout(timeout) }
    },0)
    return ()=>{controller.abort();window.clearTimeout(start);window.clearTimeout(timeout)}
  },[])
  return <main className="v31">
    <header>
      <div className="v31-bar">
        <strong><ChartCandlestick aria-hidden size={24}/>TradeForge</strong>
        <span>Paper evaluation</span>
        <span className="v31-badge"><LockKeyhole size={14}/>Read-only</span>
        {data && <div><span>{data.mode==="synthetic"?"Synthetic snapshot":"Observed snapshot"}</span>
          <b>{timestamp(data.as_of_ms)}</b></div>}
      </div>
      {data && <nav aria-label="Report views">{(Object.keys(pages) as (keyof typeof pages)[]).map(name=>{
        const Icon = pages[name]
        return <button type="button" aria-pressed={page===name} key={name} onClick={()=>setPage(name)}>
          <Icon aria-hidden size={18}/>{name}</button>
      })}</nav>}
    </header>
    <div className="v31-body">
      {data ? page==="Protection" ? <Protection data={data}/> : page==="Comparison" ? <Comparison data={data}/> :
        <Research research={data.research}/> : data===null ?
        <section role="alert"><h1><CircleAlert/>Report unavailable</h1>
          <p>No verified snapshot is available. Exposure and protection status are unknown.</p></section>
        : <p role="status">Loading the paper report…</p>}
    </div>
  </main>
}
