import {SearchInput, SelectControl} from './FormControls';
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { TickMarkType, type Time } from "lightweight-charts";
import { useWorkspacePreference } from "./useWorkspacePreference";

const zones = new Set([...Intl.supportedValuesOf("timeZone"), "UTC", "Asia/Kolkata"]);
const choices = ["auto", ...Array.from(zones).sort()];
const ZoneContext = createContext({ zone: "Asia/Kolkata", preference: "Asia/Kolkata", setZone: (_value: string) => {} });

export function TimezoneProvider({ children }: { children: ReactNode }) {
  const [preference, setZone] = useWorkspacePreference("timezone", "Asia/Kolkata", choices);
  useEffect(() => {
    const url = new URL(window.location.href);
    const requested = url.searchParams.get("timezone");
    if (!requested || !choices.includes(requested)) return;
    setZone(requested);
    url.searchParams.delete("timezone");
    window.history.replaceState(window.history.state, "", url);
  }, [setZone]);
  const zone = preference === "auto" ? Intl.DateTimeFormat().resolvedOptions().timeZone : preference;
  return <ZoneContext.Provider value={{ zone, preference, setZone }}>{children}</ZoneContext.Provider>;
}

export const useTimezone = () => useContext(ZoneContext);

export function TimezonePicker() {
  const { zone, preference, setZone } = useTimezone();
  const [query, setQuery] = useState("");
  const matches = choices.filter(value => value === preference || (value === "auto" ? "system timezone" : value.replaceAll("_", " ")).toLowerCase().includes(query.trim().toLowerCase()));
  return <div className="timezone-picker">
    <SearchInput label="Search timezones" placeholder="Search timezones…" value={query} onValueChange={setQuery}/>
    <label className="field"><span>Display timezone</span><SelectControl value={preference} onChange={event => setZone(event.target.value)}>
      {matches.map(value => <option key={value} value={value}>{value === "auto" ? "System timezone" : value.replaceAll("_", " ")}</option>)}
    </SelectControl></label>
    <small>{new Intl.DateTimeFormat("en-IN", {timeZone: zone, timeStyle: "short"}).format(new Date())} · {zone}</small>
  </div>;
}

export function useTimestampFormat() {
  const { zone } = useTimezone();
  return useMemo(() => {
    const formatter = new Intl.DateTimeFormat("en-IN", {timeZone: zone, month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23"});
    return (value: string | number) => {
      const date = new Date(value);
      return Number.isNaN(date.valueOf()) ? String(value) : formatter.format(date);
    };
  }, [zone]);
}

export function chartTimeOptions(zone: string, utc:(time:number)=>number|null=time=>time) {
  const format = (options: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat("en-GB", {timeZone: zone, ...options});
  const time = format({hour: "2-digit", minute: "2-digit", hourCycle: "h23"});
  const seconds = format({hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23"});
  const day = format({day: "numeric", month: "short"});
  const full = format({dateStyle: "medium", timeStyle: "short", hourCycle: "h23"});
  return {
    tick: (value: Time, type: TickMarkType) => {
      if(typeof value !== "number")return null;
      const instant=utc(value);
      if(instant==null)return new Date(value*1000).toISOString().slice(11,16)+' broker';
      return (type === TickMarkType.Time ? time : type === TickMarkType.TimeWithSeconds ? seconds : day).format(instant*1000);
    },
    crosshair: (value: Time) => {
      if(typeof value !== "number")return String(value);
      const instant=utc(value);
      return instant==null?new Date(value*1000).toISOString().slice(0,-1)+' broker time (UTC unverified)':full.format(instant*1000);
    },
  };
}
