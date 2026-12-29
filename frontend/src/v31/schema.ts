// Validate at the network boundary. Missing fields are distinct from explicit unknowns.
type Reader<T> = (value: unknown) => T

function reject(): never {
  throw new Error("Invalid paper report")
}

function record<T extends Record<string, Reader<unknown>>>(fields: T) {
  return (value: unknown): { [K in keyof T]: ReturnType<T[K]> } => {
    if (!value || typeof value !== "object" || Array.isArray(value)) reject()
    const source = value as Record<string, unknown>
    const result = {} as { [K in keyof T]: ReturnType<T[K]> }
    for (const key in fields) result[key] = fields[key](source[key]) as ReturnType<T[typeof key]>
    return result
  }
}

function list<T>(read: Reader<T>): Reader<T[]> {
  return value => Array.isArray(value) ? value.map(read) : reject()
}

function choice<const T extends string>(...options: T[]): Reader<T> {
  return value => options.includes(value as T) ? value as T : reject()
}

function optional<T>(read: Reader<T>): Reader<T | null> {
  return value => value === null ? null : read(value)
}

const bool: Reader<boolean> = v => typeof v === "boolean" ? v : reject()
const integer: Reader<number> = v => typeof v === "number" && Number.isSafeInteger(v) ? v : reject()
const count: Reader<number> = v => integer(v) >= 0 ? v as number : reject()
const stamp: Reader<number> = v => count(v) <= 253402300799999 ? v as number : reject()
const digest: Reader<string> = v => typeof v === "string" && /^[a-f0-9]{64}$/.test(v) ? v : reject()
const label: Reader<string> = v => typeof v === "string" && /^[a-zA-Z0-9][a-zA-Z0-9_ .:-]{0,127}$/.test(v) ? v : reject()
const n = optional(count), text = optional(label), flag = optional(bool), time = optional(stamp)
const family = choice("Original", "V3")

export const parents = ["P14", "P15", "P34", "P37", "P38", "P63", "P75"] as const
const names = { A:"Gap Retest", E:"Trend Alignment", F:"Setup Quality", J:"Exposure Guard" }
const row = record({
  family, legacy_id: choice("A","E","F","J"), name:label, run:text, policy:text, model:text,
  receipt:digest, scope:choice("FX paper"), vote:choice("control","pass","skip","invalid","missing"),
  finish_ms:n, delivery:choice("unknown","not_required","visible"), visible_ms:n,
  link:choice("none","direct","inferred"), event_hint:optional(choice("STALE","PAUSED")), outcome:label, net_cents:optional(integer),
})
const example = record({
  parent:choice(...parents), close_ms:stamp, facts_equal:bool, seq_equal:bool, rows:list(row),
})
const pool = record({
  family, open:n, pending:n, unpriced:n, unsettled:n, oldest_exit_ms:n, owner:n,
  last_mark_ms:time, reduction:choice("unknown","expired","active","revoked"),
  remaining_ms:n, risk_cents:n, entry:choice("blocked","unknown","enabled"),
  state:choice("unknown","protection_only","reconciling","stopped","observing","unpriced"),
})
const health = record({
  service_age_ms:n, provider_age_ms:n, tick_age_ms:n, observer_age_ms:n, recorder_age_ms:n,
  cursor:n, generation:n, peers:flag, gaps:n, projection_stale:flag, last_verified_ms:time, incident_ms:n,
})
const balance = record({at_ms:time, open:n, pending:n, unsettled:n, closed:n, recovered:n, digest:optional(digest)})
const research = record({
  sessions:n, trades:n, holdout:choice("unknown","sealed","revoked"), queue_ms:n, service_ms:n,
  budget_micros:n, verdict:choice("unknown","inconclusive","met","failed"), eligible:flag,
})
const sessionWindow = record({
  family,start_ms:time,stop_ms:time,slots:n,service_missing:n,feed_missing:n,closed:n,closures:n,
  books:list(record({name:label,net_cents:optional(integer)})),
})
const report = record({
  version:count, mode:choice("observed","synthetic"), as_of_ms:time,
  coverage:record({reviewed:count, decisions:count, expected:n, assessed:n}),
  pools:list(pool), windows:list(sessionWindow), health, research, examples:list(example), deadline:balance, settlement:balance,
})

export type Evidence = ReturnType<typeof report>
export type Row = ReturnType<typeof row>

export function readReport(value: unknown): Evidence {
  const data = report(value)
  const {expected, assessed} = data.coverage
  if (data.version !== 1 || data.pools.length !== 2 || data.pools[0].family === data.pools[1].family ||
      data.examples.length !== parents.length || new Set(data.examples.map(x=>x.parent)).size !== parents.length ||
      (expected !== null && assessed !== null && assessed > expected)) reject()
  const {health:h, research:r, as_of_ms:asOf} = data
  if (r.eligible && (r.verdict!=="met" || r.holdout!=="sealed" || (r.sessions??0)<30 || (r.trades??0)<100)) reject()
  if (h.projection_stale===false && (h.cursor===null || h.generation===null || h.last_verified_ms===null)) reject()
  for (const ms of [h.last_verified_ms,...data.pools.map(p=>p.last_mark_ms)]) {
    if (ms!==null && (asOf===null || ms>asOf)) reject()
  }
  const ages = [h.observer_age_ms,h.recorder_age_ms,h.tick_age_ms,h.service_age_ms,h.provider_age_ms]
  for (const p of data.pools) {
    if (p.unpriced!==null && (p.open===null || p.unpriced>p.open)) reject()
    if (p.reduction==="active" ? !p.remaining_ms || p.owner===null : p.remaining_ms) reject()
    if (p.state==="unpriced" && !p.unpriced) reject()
    if (p.entry==="enabled" && (p.state!=="observing" || p.reduction!=="active" || p.unpriced!==0 ||
      p.unsettled!==0 || h.projection_stale!==false || !h.peers || ages.some(age=>age===null || age>=5000))) reject()
  }
  if (data.windows.length !== 2 || data.windows[0].family === data.windows[1].family) reject()
  for (const w of data.windows) {
    if (w.books.length !== (w.family === "V3" ? 12 : 6) || new Set(w.books.map(b=>b.name)).size !== w.books.length ||
        (w.start_ms !== null && w.stop_ms !== null && w.start_ms > w.stop_ms)) reject()
  }
  for (const parent of data.examples) {
    const keys = new Set<string>()
    for (const r of parent.rows) {
      if (r.name !== names[r.legacy_id] || (r.family === "Original" && r.legacy_id === "J") ||
          (r.delivery === "visible") !== (r.visible_ms !== null) ||
          (r.visible_ms !== null && r.finish_ms !== null && r.visible_ms < r.finish_ms) ||
          ((r.outcome === "stop" || r.outcome === "recovery") !== (r.net_cents !== null))) reject()
      keys.add(r.family + r.legacy_id)
    }
    if (parent.rows.length !== 7 || keys.size !== 7) reject()
  }
  return data
}
