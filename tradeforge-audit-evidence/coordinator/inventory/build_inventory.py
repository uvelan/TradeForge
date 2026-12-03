"""Build the source and worker reconciliation CSV from local audit evidence."""
import csv
import json
import re
from collections import Counter
from pathlib import Path

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
E = ROOT / "tradeforge-audit-evidence"
rows = []

def read(path):
    return (ROOT / path).read_text(encoding="utf-8-sig")

def write(id, category, owner, intended, entry, prerequisite, coverage, behavior, reason, evidence,
          parent="", default="", values="", units="", scope="", storage="", save="", effect=""):
    rows.append(dict(id=id, category=category, owner=owner, intended_behavior=intended, entry=entry,
                     prerequisites=prerequisite, coverage=coverage.lower(), behavior=behavior.lower(),
                     evidence_or_gap=reason, evidence=evidence, parent_id=parent, default=default,
                     valid_values=values, units=units, scope=scope, persistence=storage, save=save, expected_effect=effect))

def md(path, pattern):
    for line, body in enumerate(read(path).splitlines(), 1):
        if re.match(r"\| "+pattern+r" \|", body):
            yield line, [cell.strip().replace("`", "") for cell in body.split("|")[1:-1]]

def refs(label, body):
    return " | ".join(dict.fromkeys(
        str((Path(label).parent / link).as_posix()) for link in re.findall(r"\]\(([^)]+)\)",body)
        if (ROOT / Path(label).parent / link.split("#")[0]).is_file()
    ))

backend = "tradeforge-audit-evidence/backend/README.md"
ui = "tradeforge-audit-evidence/ui/UI-SETTINGS.md"
workflow = "tradeforge-audit-evidence/workflow/README.md"
observer = "tradeforge-audit-evidence/chart/observer/README.md"
analyst = "tradeforge-audit-evidence/analyst/README.md"
ops = "tradeforge-audit-evidence/backend/operations.csv"
cap = {}
for n, c in md(backend, r"BE-\d+"):
    id, entry, intended, cov, behavior, reason = c
    cap[id] = (entry, intended)
    write(id,"backend capability","backend",intended,entry,"See capability evidence for store, provider or input conditions",
          cov,behavior,reason,f"{backend}#L{n} | {refs(backend,reason)}".rstrip(" |"))
probe = json.loads(read("tradeforge-audit-evidence/backend/probe.json"))
route_index = {(x["method"],x["path"]):x for x in probe["routes"]}
for n, item in enumerate(csv.DictReader(read(ops).splitlines()),2):
    id, parent, owner, method, route, handler, cov, status, reason = item.values()
    behavior = "indeterminate"
    route_expr = re.compile(re.sub(r"\\\{[^{}]*\\\}",r"[^/]+",re.escape(route))+r"$")
    matches = [x for x in probe["checks"] if x["method"]==method and route_expr.fullmatch(x["route"]) and
               ((method,x["route"]) not in route_index or x["route"]==route)]
    if matches:
        behavior = "pass" if all(x["actual"]==x["expected"] for x in matches) else "fail"
    req = "Mounted FastAPI application; "
    req += "published or saved record ID where applicable" if "{" in route else cap[parent][0]+" inputs and configuration"
    write(id,"API operation",owner,handler,f"{method} {route}",req,cov,behavior,
          f"{status}. {reason}",f"{ops}#L{n} | tradeforge-audit-evidence/backend/probe.json",parent)

for n, c in md(ui,r"UI-\d+"):
    id, entry, cov, behavior, reason = c
    write(id,"UI surface","UI/settings",entry,entry.split("→")[0].strip(),
          entry.split("→")[-1].strip() if "→" in entry else "Running frontend and reachable API",
          cov,behavior,reason,f"{ui}#L{n} | {refs(ui,reason)}".rstrip(" |"))

for n,c in md(workflow,r"WF-\d+"):
    id, desc, cov, behavior, reason = c
    write(id,"workflow","workflow",desc,desc.split("→")[0].strip(),"See workflow evidence for dataset, input and test fixture",
          cov,behavior,reason,f"{workflow}#L{n} | {refs(workflow,reason)}".rstrip(" |"))

group = {}
for n,c in md(ui,r"SET-\d+"):
    id, loc, persist, result = c
    group[id]=n
    # Existing group references are retained as crosswalk, not counted as a second settings claim.
    write(id,"settings crosswalk","UI/settings",loc,loc.split("→")[0].strip(),
          "See individual controls for applicability","source only","indeterminate",
          "Worker group retained only for ID/reference reconciliation. Use its individual controls for dispositions.",
          f"{ui}#L{n} | {refs(ui,result)}".rstrip(" |"))

def pref(parent,key,label,default,values,units,effect,source,cov="source only",behavior="indeterminate",why="",
         storage=None,scope="Browser profile and origin",save="Immediate on change",entry=""):
    source = "frontend/src/"+source
    if not why:
        why = "Source binding identified. No isolated change-and-consumer observation for this specific control."
    parent_ref = f"{ui}#L{group[parent]}" if parent in group else ui
    write(parent+"."+key,"setting","UI/settings",label,entry or ("Settings" if parent in {f"SET-0{i}" for i in range(1,6)} else "Market Terminal"),
          "Visible when the named pane, source or evidence record is applicable",cov,behavior,why,
          f"{source} | {parent_ref}",parent,default,values,units,scope,
          f"localStorage tradeforge.workspace.{key}" if storage is None else storage,save,effect)

def runtime(parent,key,label,default,values,units,effect,source,why,cov="runtime exercised",behavior="pass",**kw):
    pref(parent,key,label,default,values,units,effect,source,cov,behavior,why,**kw)

runtime("SET-01","timezone","Display timezone","Asia/Kolkata","Supported IANA zones, UTC, System timezone","zone","Chart, footer and timestamp formatters change","timezone.tsx#L10","UTC survived refresh; Reset and invalid legacy fallback exercised (ui/dense-settings.json).")
runtime("SET-02","density","Workspace density","compact","compact, comfortable","mode","Changes shell density and spacing","App.tsx#L137","Comfortable survived refresh; preset capture/reset is tracked separately (ui/dense-settings.json).")
for idx,(key,label,default) in enumerate([
    ("candles-up","Rising main","#2cd8ae"),("candles-down","Falling main","#ea6a80"),
    ("comparison-up","Rising comparison","#74a2ff"),("comparison-down","Falling comparison","#c393f6")],8):
    runtime("SET-03",key,label,default,"Six-digit hex RGB","color","Changes matching chart candle bodies","candleColors.tsx#L"+str(idx),
            "Opaque pixels matched each custom color after refresh; dedicated Reset and invalid legacy fallback passed (ui/extra-settings.json).")
runtime("SET-04","command-shortcut","Command palette shortcut","Ctrl+K","Ctrl+K, Ctrl+Shift+K, Alt+K","key chord",
        "Changes command palette dispatch","CommandPalette.tsx#L13","Ctrl+K and Alt+K opened; old binding disabled; Alt+K survived refresh. Ctrl+Shift+K and result focus return unverified (ui/extra-settings.json).",cov="partial")
for key,label,domain,why,behavior,cov in [
    ("preset-name","Workspace preset name","Nonempty name up to 60 characters; up to 20 presets","Named capture verified; 20-item stress unverified","pass","partial"),
    ("preset-import","Import workspace preset","v1 JSON, ≤100 KB; allowlisted typed keys","Invalid schema and timezone rejected; successful external import matrix unverified","pass","partial"),
    ("preset-restore","Restore workspace preset","Saved v1 preset; explicit confirmation","Capture omits density even after user changes it","fail","runtime exercised"),
    ("restore-defaults","Restore default preferences","Explicit confirmation","Cancel preserved stored values; confirming reset cleared UTC but preserved density","fail","runtime exercised"),
]:
    runtime("SET-05",key,label,"None",domain,"record","Changes selected preferences or preset collection",
            "WorkspacePresets.tsx#L7",why+" (ui/dense-settings.json).",cov,behavior,
            storage="localStorage tradeforge.presets.v1 and allowlisted tradeforge.workspace keys",save="Explicit action; restore reloads")
for panel,sizes in [("watchlist","160, 220, 280, 340"),("toolbar","72, 112, 152, 192"),
                    ("evidence","180, 280, 380, 480"),("chart-tools","44, 56, 68, 80")]:
    pref("SET-06","panel-"+panel,panel+" visibility","shown","shown, collapsed","state","Shows/collapses panel","WorkspacePanels.tsx#L48")
    pref("SET-06","panel-"+panel+"-size",panel+" size","auto","auto, "+sizes,"CSS px","Resizes panel","WorkspacePanels.tsx#L48")
runtime("SET-07","dock-side","Inspector dock side","right","right, left","side","Moves the shared inspector","WorkspacePanels.tsx#L156",
        "Separate dock select moved inspector; Layout menu actions are clipped (ui/dense-settings.json).")
runtime("SET-07","dock-width","Inspector dock width","auto","Responsive clamped widths; keyboard or drag","CSS px",
        "Resizes inspector and plot area","WorkspacePanels.tsx#L19","Measured 320→304 px and dedicated reset (ui/dense-settings.json).",
        save="Keyboard/drag commits size; Reset removes stored width")
runtime("SET-08","source","Chart source","MT5","MT5, MT5_SAVED, DUKASCOPY_SAVED, Binance Spot, DEMO","feed",
        "Selects chart data endpoint and allowed replay/actions","App.tsx#L268","MT5 and DEMO loaded; genuine saved Dukascopy exercised in WF-02. Source selector matrix remains incomplete.",cov="partial")
frames="M1, M3, M5, M15, M30, H1, H4, D1"
for k,d,a,u,l in [("forex-symbol","EURUSD","Configured forex watch symbols","instrument",266),
                    ("broker-symbol","EURUSD","MT5 instrument catalog","instrument",272),("timeframe","M5",frames,"frame",267)]:
    runtime("SET-09",k,k.replace("-"," ").title(),d,a,u,"Requests chart series for selected instrument/frame",
            "App.tsx#L"+str(l),"Default plus archived real EURUSD, M15 and USDJPY switching observed; full domain and rapid stale-response checks remain open (chart/observer/verification-observations.json).",cov="partial")
runtime("SET-10","chart-views","Chart layout pane count","1","1, 2, 3, 4","panes","Changes chart workspace grid",
        "App.tsx#L314","All four canvases rendered; four-way simultaneous visibility failed (ui/pane-layout.json).",behavior="fail")
for pane in (2,3,4):
    for kind,values in (("symbol","Source instrument catalog"),("timeframe",frames)):
        pref("SET-10",f"view-{pane}-{kind}",f"Pane {pane} {kind}","Pane-specific runtime fallback",values,kind,
             f"Requests that pane's {kind}","chartViews.tsx#L70")
for name in ("crosshair","range","zoom","instrument","timeframe","replay"):
    pref("SET-11","link-"+name,"Link "+name,"on" if name=="replay" else "off","on, off","toggle",
         "Synchronizes "+name+" across available panes","App.tsx#L316")
for key,label,default,options,line in [
    ("chart-comparison","SMT comparison instrument","auto","auto, none, eligible peer instruments",274),
    ("show-smt","Mark SMT","on","on, off",324),("comparison-placement","Comparison placement","Overlay","Overlay, New pane",329),
]:
    runtime("SET-12",key,label,default,options,"mode","Changes comparison or SMT markers","App.tsx#L"+str(line),
            "Default or selected overlay observed in paired replay; disable/placement combinations and persistence open (chart/observer/README.md).",cov="partial")
for k,d,a,u,l in [("width","3","2–20","bars",325),("alignment","0","0–10","bars",326),
                  ("tolerance","0.5","0–100","bps",327),("confirmation","1","0–20","bars",328)]:
    why = {"alignment":"Exact UTC match at zero observed; nonzero matching unverified.",
           "confirmation":"Zero confirmed one candle before one; both directions independently checked.",
           "width":"Widths two and three represented in expectations; independent runtime field toggle unverified.",
           "tolerance":"Default 0.5 used in calculations; alternate thresholds unverified."}[k]
    runtime("SET-13","smt-"+k,"SMT "+k,d,a,u,"Recomputes paired pivots/candidate eligibility","App.tsx#L"+str(l),
            why+" (chart/observer/smt-retest-observations.json; analyst/event-expectations.json).",cov="partial",
            behavior="pass" if k in ("alignment","confirmation") else "indeterminate")
for key,label,d,a,u,l in [
    ("drawing-snap","Snap drawing anchors","off","on, off","toggle",244),
    ("drawing-tool","Drawing tool","trend","Registered drawing tool identifiers","tool",284),
    ("drawing-toolbox","Drawing toolbox expanded","closed","open, closed","state",285),
    ("drawing-color-{slot}","Drawing color","#55d9b5","CSS color picker hex","color",105),
]:
    runtime("SET-14",key,label,d,a,u,"Changes new drawing tool, appearance or anchors","Drawings.tsx#L"+str(l),
            "Picker and native snap on/off exercised; color/default cross-pane case not isolated (WF-04).",cov="partial",
            behavior="indeterminate" if "color" in key else "pass")
for region,zone,hours,kill in [
    ("asia","Asia/Tokyo","09:00–17:00","09:00–11:00"),
    ("london","Europe/London","08:00–16:00","08:00–10:00"),
    ("new-york","America/New_York","08:00–16:00","08:00–10:00"),
]:
    for key,label,d,u,l in [("session","Hours",hours,"HH:MM–HH:MM",58),("kill","Kill zone",kill,"HH:MM–HH:MM",59),
                             ("overlay","Overlay","off","toggle",60),("levels","Levels","off","toggle",72)]:
        tested=region=="asia" and key=="session"
        pref("SET-15",f"{key}-v1-{region}",f"{region} {label}",d,"Valid same-day times in "+zone if "HH" in u else "on, off",u,
             "Updates session strip or plot for "+region,"SessionIntelligence.tsx#L"+str(l),
             "runtime exercised" if tested else "source only","pass" if tested else "indeterminate",
             "Invalid hours rejected; 10:00–12:00 Tokyo changed strip to 06:30–08:30 IST and survived refresh (ui/extra-settings.json)." if tested else "")
for key,label,d,a,u,l in [
    ("indicator","Primary indicator selection","none","No indicator or compatible catalog ID","ID",160),
    ("indicator-period","Primary indicator period","Blank uses catalog default","Catalog bounds; integer","bars",161),
    ("analytical-timing","Evidence timing policy","LEGACY_RESEARCH","LEGACY_RESEARCH, STRICT_CAUSAL","mode",158),
    ("indicators-v1","Indicator library selection","[]","Up to 8 catalog entries","records",141),
]:
    pref("SET-16",key,label,d,a,u,"Changes indicator payload and render for selected pane","indicators.tsx#L"+str(l),
         "partial","pass" if key!="analytical-timing" else "indeterminate",
         "Library and individual real-data modes exercised, but not a full carryover/timing-policy matrix (chart/observer/README.md).",
         scope="Primary pane or independent secondary pane",
         storage="localStorage tradeforge.workspace.{pane-}"+key if key!="indicators-v1" else "localStorage tradeforge.workspace.indicators-v1[-{pane}]")

catalog_path = "tradeforge-audit-evidence/chart/catalog.json"
catalog = json.loads(read(catalog_path))
indicator_source = read("frontend/src/indicators.tsx")
for row in rows:
    if row["id"].startswith("SET-10.view-"):
        pane = row["id"].split("-")[2]
        if row["id"].endswith("timeframe"):
            row["default"] = {"2":"H1","3":"M15","4":"H4"}[pane]
            row["persistence"] = "localStorage tradeforge.workspace."+("secondary-timeframe" if pane=="2" else f"view-{pane}-frame")
        else:
            row["default"]="Blank; current main symbol fallback"
    for wrong,right in (("panel-evidence","panel-inspector"),("panel-chart-tools","panel-tools")):
        if wrong in row["id"]:
            row["id"]=row["id"].replace(wrong,right)
            row["persistence"]=row["persistence"].replace(wrong,right)

def ind_setting(ind,key,label,default,values,units,lin,why="",storage_key=None,display=False,behavior=None,effect=None):
    pref("SET-17",ind+"."+key,label,"Unset" if default is None else str(default).lower() if isinstance(default,bool) else str(default),
         values,units,effect or (f"Show or hide the {label} chart annotations" if display else f"Update {ind.replace('_',' ')} calculation or evidence using {label}"),
         f"indicators.tsx#L{lin}","partial" if why else "source only",behavior or ("pass" if why else "indeterminate"),why,
         storage="localStorage tradeforge.workspace.indicators-v1[-{pane}] → "+ind+"."+ (storage_key or key),
         scope="Per indicator per chart pane",entry="Market Terminal → Indicators & layers → "+ind.replace("_"," "))

def apply_schedule(ind,key,lin,why=""):
    ind_setting(ind,key+".kind","Market schedule","unknown","unknown, continuous, forex_weekly","mode",lin,why)
    ind_setting(ind,key+".timezone","Market timezone","America/New_York","IANA timezone; forex_weekly only","zone",lin+5)
    ind_setting(ind,key+".sunday_open","Sunday open","17:00","Valid wall time; forex_weekly only","HH:MM",lin+7)
    ind_setting(ind,key+".friday_close","Friday close","17:00","Valid wall time; forex_weekly only","HH:MM",lin+9)

bounds = {}
for lineno,line in enumerate(indicator_source.splitlines(),1):
    for k,label,a,b in re.findall(r'\["([a-z_]+)","([^"]+)",(\d+),(\d+|Infinity|Number.MAX_VALUE)',line):
        family = "structure" if lineno<450 else "liquidity" if lineno<550 else "crt" if lineno<640 else "ob" if lineno<710 else "fvg"
        units = ("bps" if "bps" in k else "%" if "_pct" in k else "count" if "touches" in k or k=="max_ranges"
                 else "ticks" if k=="min_ticks" else "ATR multiplier" if k=="atr_multiple"
                 else "bars" if any(x in k for x in ("age","lookback","left","right","period","separation")) else "price")
        bounds[family,k]=(label,a+"–"+("unbounded in UI" if b in ("Infinity","Number.MAX_VALUE") else b),units,lineno)

for item in catalog:
    ind,p = item["id"],item["parameters"]
    if item["period"] is not None:
        b=p["period"]
        ind_setting(ind,"period","Library period",item["period"],f"{b['min']}–{b['max']}; integer","bars",380,
                    "Default and five exercised on genuine M5 at nine cutoffs; see observer numerical evidence and analyst expectations. All valid periods and carryover remain unverified.")
    if "session" in p:
        for key,line,domain,u in [("timezone",383,"IANA timezone","zone"),("start",384,"Valid session start time","HH:MM"),("end",385,"Valid session end time","HH:MM")]:
            ind_setting(ind,"session."+key,"Indicator session "+key,p["session"][key],domain,u,line)
    if "schedule" in p:
        apply_schedule(ind,"schedules.{source-symbol-feed-basis}",797,
            "Continuous and configured forex schedules exercised; unknown and boundary differences remain uncovered (chart/observer/prior-retest-observations.json).")
    for family in ("structure","liquidity","fvg","ob","crt"):
        for key,value in p.get(family,{}).items():
            if (family,key) in bounds:
                label,domain,units,line=bounds[family,key]
                why = ("5 and 1 bps caused different pools/sweeps on genuine M5 (chart/observer/events-observations.json)."
                       if key=="equality_bps" else "")
                ind_setting(ind,family+"."+key,label,value,domain,units,line,why)
    if "structure" in p:
        defaults=p["structure"]
        for key,domain,line,why in [
            ("algorithm_version","1 reset on each gap, 2 calendar continuity",402,"v1/v2 used on a contiguous real grid; scheduled closure difference not independently exercised."),
            ("price_source","wick, close",430,"Actual wick/close switch changed structure pivots and transition in genuine M5."),
            ("ties","strict, earliest",434,""),
        ]:
            ind_setting(ind,"structure."+key,key.replace("_"," "),defaults[key],domain,"mode",line,
                        why if ind=="market_structure" else "")
        apply_schedule(ind,"schedules.{source-symbol-feed-basis}",407)
        if ind!="liquidity_sweeps":
            ind_setting(ind,"structure.wick_candidates","Calculate wick candidates",False,"true, false","toggle",437,
                        "Provisional wick candidate observed when enabled; complete off/on validation remains open." if ind=="market_structure" else "")
        if ind=="order_blocks":
            ind_setting(ind,"structure.history_start","OB archive start",None,"Valid UTC date-time on saved source; sets history cap 10,000 instead of 2,000","UTC datetime",426)
    displays={"market_structure":("visibility","swings breaks candidates",440),
              "liquidity_sweeps":("liquidityVisibility","zones sweeps candidates terminal",510),
              "fair_value_gap":("fvgVisibility","bullish bearish active partial full invalidated expired",764),
              "order_blocks":("obVisibility","bullish bearish active partial full invalidated expired touched",676),
              "candle_range_theory":("crtVisibility","ranges midpoint high low expansion ambiguous terminal",610)}
    if ind in displays:
        prop, keys, line=displays[ind]
        for key in keys.split():
            ind_setting(ind,prop+"."+key,key,True,"true, false","toggle",line,display=True)
    for family,fields in {
        "fvg":[("displacement","none, directional_body_bps_v1","mode",750),("mitigation","wick, close","mode",753),
               ("history_start","Valid UTC date-time on saved source; sets history cap 10,000 instead of 2,000","UTC datetime",746)],
        "ob":[("geometry","wick, body","mode",666),("mitigation","wick, close","mode",668),
              ("allow_choch","true, false","toggle",670),("include_context","true, false","toggle",672)],
        "crt":[("reference_frame","M5→H1, M15→H4/D1, H1→D1","frame",577),
               ("history_start","Valid UTC date-time on saved source; enables native choice and sets 10,000-bar cap","UTC datetime",581),
               ("reference_mode","aggregated, native; saved history start required","mode",584),
               ("reference_start","Optional fixed UTC reference start aligned to reference frame","UTC datetime",588),
               ("daily_timezone","IANA timezone; D1 reference","zone",591),("daily_boundary","Valid wall time; D1 reference","HH:MM",592),
               ("invalidate","sweep_extreme, reference_boundary, none","mode",605),("include_context","true, false","toggle",608)],
    }.items():
        if family not in p:
            continue
        for key,domain,u,line in fields:
            why={("fvg","mitigation"):"Same-cutoff wick and close lifecycle observed (chart/observer/events-observations.json).",
                 ("ob","geometry"):"Genuine wick/body boundaries and diverging lifecycle observed (chart/observer/events-observations.json).",
                 ("crt","reference_frame"):"Fixed H1 on M5 matched bar-close timing; H4/D1 unverified (chart/observer/targeted-observations.json).",
                 ("crt","reference_start"):"Fixed H1 reference from 08:00 observed at 09:00; alternate cutoffs unverified."}.get((family,key),"")
            ind_setting(ind,family+"."+key,key.replace("_"," "),p[family][key],domain,u,line,why)
    if "fvg" in p or "crt" in p:
        apply_schedule(ind, "schedules.{source-symbol-feed-basis}" if "fvg" in p else "crt.market_schedule", 756 if "fvg" in p else 594)
    if "fvg" in p:
        ind_setting(ind,"tickSize.{source-symbol-feed-basis}.size","Declared tick size",None,"Positive numeric value; minimum ticks > 0","price/tick",739)
        ind_setting(ind,"tickSize.{source-symbol-feed-basis}.reference","Tick source reference",None,"Nonempty reference up to 120 characters; minimum ticks > 0","text",742)
    if "ob" in p or "crt" in p:
        ind_setting(ind,"contextPolicy","Context policy","independent","shared, independent; include context enabled","mode",332)

for key,default,domain,src in [
    ("replay-h1-view","primary","Available H1 evidence pane","ReplayH1Evidence.tsx#L47"),
    ("replay-structure-pane.{session}","primary","Eligible structure pane","ReplayStructureEvidence.tsx#L23"),
    ("replay-structure-open.{session}","off","on, off","ReplayStructureEvidence.tsx#L24"),
    ("replay-structure-event.{session}.{pane}","","Known replay event ID","ReplayStructureEvidence.tsx#L47"),
    ("replay-zones-pane.{session}","primary","Eligible zone pane","ReplayZoneEvidence.tsx#L17"),
    ("replay-zones-open.{session}","off","on, off","ReplayZoneEvidence.tsx#L18"),
    ("replay-zones-mitigation.{session}","wick","wick, close","ReplayZoneEvidence.tsx#L19"),
    ("replay-zones-selected.{session}.{pane}.{mitigation}","","Known zone revision ID","ReplayZoneEvidence.tsx#L49"),
    ("replay-crt-pane.{session}","primary","Eligible CRT pane","ReplayCrtEvidence.tsx#L19"),
    ("replay-crt-open.{session}","off","on, off","ReplayCrtEvidence.tsx#L20"),
    ("replay-crt-cutoff.{session}","","Eligible recorded cutoff","ReplayCrtEvidence.tsx#L21"),
    ("replay-crt-selected.{session}.{pane}","","Known CRT event ID","ReplayCrtEvidence.tsx#L81"),
    ("replay-confluence-open.{session}","off","on, off","ReplayConfluenceEvidence.tsx#L30"),
    ("replay-confluence-selected.{session}","","Known confluence event ID","ReplayConfluenceEvidence.tsx#L66"),
    ("recorded-smt-family.{scope}","","Currently available strict evidence family","FrozenSmtReceipt.tsx#L38"),
]:
    is_zone = key.startswith("replay-zones") and any(x in key for x in ("open","selected","pane"))
    pref("SET-18",key,key.replace("-"," "),default or "Blank",domain,"ID or state","Changes visible frozen replay evidence",src,
         "partial" if is_zone else "source only","pass" if is_zone else "indeterminate",
         "Genuine selected zone reopened; no full pane/mitigation/filter matrix (chart/t10-zones/zones-journey-restart.json)." if is_zone else "",
         scope="Replay session; pane and mitigation where key specifies")


families = {
    "previous_day":("IND-PREVIOUS-DAY","IND-LEVELS",34,"Both schedules agreed at 00:05; UTC basis and unknown-mode coverage remain limited."),
    "previous_week":("IND-PREVIOUS-WEEK","IND-LEVELS",34,"Unavailable under both schedules as expected in sampled window; no positive complete week, so correctness remains indeterminate."),
    "session_asia":("IND-SESSION-ASIA","",33,"Default completion at 09:00 UTC matched; custom/DST settings remain pending."),
    "session_london":("IND-SESSION-LONDON","",33,"Default completion at 17:00 UTC matched; custom/DST settings remain pending."),
    "session_new_york":("IND-SESSION-NY","",33,"Default completion at 22:00 UTC matched. Incomplete Thursday stayed provisional."),
    "market_structure":("IND-MARKET-STRUCTURE","IND-STRUCT-A/B",30,"Wick and close pivot paths and lifecycle sampled on continuous archive; scheduled continuity divergence remains unverified."),
    "liquidity_sweeps":("IND-LIQUIDITY-SWEEPS","IND-LIQ-A/B",31,"Five and one bps cases matched, with lifecycle/reclaim/age matrix incomplete."),
    "fair_value_gap":("IND-FAIR-VALUE-GAP","IND-FVG-A/B/C",28,"Wick and close lifecycle, bullish/bearish and equality near-miss sampled; tick/ATR/threshold limits unverified."),
    "order_blocks":("IND-ORDER-BLOCKS","IND-OB-A",32,"Genuine wick/body bounds matched; context and threshold modes remain open."),
    "candle_range_theory":("IND-CANDLE-RANGE-THEORY","IND-CRT-A/B",29,"Fixed aggregated H1 matched; rolling, native and higher frames remain open."),
}
for n,item in enumerate(catalog):
    id,parent,line,why = families.get(item["id"],("IND-"+item["id"].upper(),"",27,
        "Default and P5 genuine cases sampled. Warm-up and replay cutoff comparisons are scoped to archived M5; all periods, source and gap cases remain open."))
    write(id,"indicator family","chart/replay",item["label"],"Market Terminal → Indicators & layers → "+item["label"],
          "Valid OHLC and required lookback; compatible timeframes: "+", ".join(item["timeframes"]),"partial",
          "indeterminate" if item["id"]=="previous_week" else "pass",why,
          f"{catalog_path} | {observer}#L{line} | {analyst}",parent)

def mode(id,parent,title,src,req,reason="",behavior="indeterminate"):
    write(id,"indicator mode","chart/replay",title,"Market Terminal → indicator or frozen replay control",req,
          "partial" if reason else "source only",behavior,
          reason or "Source supports the mode. Isolated genuine inputs plus a mode-specific independent and browser comparison are missing.",src,parent)

for item in catalog:
    bounds_data=item["parameters"].get("period")
    if not bounds_data:
        continue
    parent="IND-"+item["id"].upper()
    for period in (item["period"],5):
        mode(parent+"-P"+str(period),parent,f"Calculate and draw {item['label']} at period {period}",
             f"{catalog_path} | {observer}#L27 | tradeforge-audit-evidence/analyst/numerical-expectations.json | tradeforge-audit-evidence/evaluator/numerical-crosscheck.json",
             "Genuine EURUSD M5 with seed from source archive and visible cutoff",
             "Sampled real-data calculation and browser checks, including settled retests. All other settings, dense ownership and physical replay states remain separate.","pass")

for parent,code,title,src,req,reason,result in [
    ("IND-PREVIOUS-DAY","CONTINUOUS","Previous UTC day under a 24/7 requirement","indicator_coverage.py","Complete prior UTC day","Both plotted exact range from 00:05; absent prior day with gaps.","pass"),
    ("IND-PREVIOUS-DAY","FOREX","Previous UTC day under forex calendar","indicator_coverage.py","Prior UTC day with complete expected opens","Genuine case matched UTC boundary at 00:05.","pass"),
    ("IND-PREVIOUS-DAY","UNKNOWN","Unknown schedule disallows confirmed prior day","indicator_coverage.py","Unknown market hours","","indeterminate"),
    ("IND-PREVIOUS-WEEK","CONTINUOUS","Previous UTC week under a 24/7 requirement","indicator_coverage.py","Complete prior UTC week","Unavailable sampled correctly; complete archive absent.","indeterminate"),
    ("IND-PREVIOUS-WEEK","FOREX","Previous UTC week under forex calendar","indicator_coverage.py","Complete prior expected FX opens","Unavailable sampled correctly; prior Friday/Sunday source span incomplete.","indeterminate"),
    ("IND-PREVIOUS-WEEK","UNKNOWN","Unknown schedule disallows confirmed prior week","indicator_coverage.py","Unknown market hours","","indeterminate"),
    ("IND-MARKET-STRUCTURE","V1-WICK","Structure v1 gap resets and wick pivots","market_structure.py","Genuine archive with visible break","Wick variant yielded 08:50 provisional candidate and 08:55 invalidation.","pass"),
    ("IND-MARKET-STRUCTURE","V1-CLOSE","Structure v1 using closing-price pivots","market_structure.py","Genuine archive with visible break","Close variant confirmed earlier CHOCH and no wick-case transition.","pass"),
    ("IND-MARKET-STRUCTURE","V2","Structure v2 calendar continuity","market_structure.py","Declared schedule and gap across scheduled boundary","Tested on same contiguous grid as v1; scheduled gap difference unverified.","indeterminate"),
    ("IND-LIQUIDITY-SWEEPS","5BPS","Equal pool anchor tolerance 5 bps","liquidity.py","Pivot stream","Threshold setting exercised and matched on genuine candles.","pass"),
    ("IND-LIQUIDITY-SWEEPS","1BPS","Equal pool anchor tolerance 1 bps","liquidity.py","Pivot stream","Threshold setting exercised and changed pools/sweeps with matched source observations.","pass"),
    ("IND-FAIR-VALUE-GAP","WICK","FVG penetration with wick mitigation","fvg.py","Three consecutive known bars","Both directions and wick depth sampled in genuine footage.","pass"),
    ("IND-FAIR-VALUE-GAP","CLOSE","FVG penetration with close mitigation","fvg.py","Three consecutive known bars","Later close beyond boundary invalidated genuine bullish gap.","pass"),
    ("IND-FAIR-VALUE-GAP","DISPLACEMENT","Directional-body displacement gate","fvg.py","Middle candle with comparable body","", "indeterminate"),
    ("IND-FAIR-VALUE-GAP","TICK-ATR","Tick and ATR threshold gates","fvg.py","Declared tick size and enough ATR lookback","", "indeterminate"),
    ("IND-ORDER-BLOCKS","WICK","Order-block wick geometry","order_blocks.py","Confirmed structural break and opposing candle","Genuine width and lifecycle sampled under wick mitigation.","pass"),
    ("IND-ORDER-BLOCKS","BODY","Order-block body geometry","order_blocks.py","Confirmed structural break and opposing candle","Genuine width and lifecycle diverged from wick geometry as expected.","pass"),
    ("IND-ORDER-BLOCKS","CLOSE-MITIGATION","Order-block close mitigation","order_blocks.py","Known zone and bar that distinguishes wick/close","Independent cases exist; no matching isolated browser switch documented.","indeterminate"),
    ("IND-ORDER-BLOCKS","CONTEXT","Link OB to FVG and liquidity witnesses","order_blocks.py","Known zone and context configured","", "indeterminate"),
    ("IND-CANDLE-RANGE-THEORY","FIXED-H1","Fixed aggregated H1 reference on M5","crt.py","Complete twelve M5 source bars","Range absent before H1 closes; sweep eligibility matched.","pass"),
    ("IND-CANDLE-RANGE-THEORY","ROLLING","Rolling aggregated CRT reference","crt.py","Complete supported reference frame and active bars","", "indeterminate"),
    ("IND-CANDLE-RANGE-THEORY","H4-D1","Aggregated M15→H4/D1 and H1→D1","crt.py","Complete supported lower-timeframe history","", "indeterminate"),
    ("IND-CANDLE-RANGE-THEORY","NATIVE","Native higher-timeframe CRT","crt.py","Matching native archive partition", "No native H1/H4/D1 partitions in sampled catalog.","indeterminate"),
    ("IND-CANDLE-RANGE-THEORY","CONTEXT","Independent/shared context and invalidation modes","crt.py","Eligible range and linked context","", "indeterminate"),
    ("IND-SMT","ZERO","Exact UTC match and zero-bar confirmation","smt.py","Paired EURUSD/GBPUSD M5 archives","Bull and bear pivot prices and immediate confirmation matched. Strict arrival timing is outside this result.","pass"),
    ("IND-SMT","ONE","Exact UTC match and one-bar confirmation","smt.py","Paired EURUSD/GBPUSD M5 archives","First candidate and next-bar confirmations matched. Default chart omits candidate markers.","pass"),
    ("IND-SMT","NONZERO-MATCH","Nonzero alignment tolerance","smt.py","Noncoincident eligible peer pivots","", "indeterminate"),
    ("IND-SMT","STRICT","Strict recorded timing","smt_causal.py","Timestamp-authoritative arrival records","Nominal historical closes alone cannot establish recorded arrival times.","indeterminate"),
    ("IND-SMT","MISSING-PEER","Missing peer handling","smt.py","Primary partition, peer absent","Expected no match established. Isolated browser path pending.","indeterminate"),
]:
    if parent=="IND-SMT" and code=="ZERO":
        write(parent,"indicator family","chart/replay","Detect divergence and confirmation across eligible pivots",
              "Market Terminal → Evidence → Mark SMT","Comparable paired bars in the selected policy","partial","pass",
              "Nominal confirmation matched under exact alignment for zero and one; strict arrival and nonzero alignment unresolved.",
              f"{analyst}#L25 | {observer}#L35","IND-SMT-A/B")
    mode(parent+"-"+code,parent,title,f"research_backend/app/{src} | {analyst} | {observer}",req,reason,result)

for n,c in md(analyst,r"IND-.+?"):
    raw_id=c[0]
    for token in raw_id.split(", "):
        if " " in token:
            token=token.split()[0]
        for piece in token.split("/"):
            if not piece.startswith("IND-"):
                piece=token.rsplit("-",1)[0]+"-"+piece
            if piece not in {x["id"] for x in rows}:
                write(piece,"indicator case","indicator analyst","Independently derive rule expectations for named qualifying and near-miss cases",
                      "Local raw archive and independent oracle","Dataset, range, preserved cutoff and applicable rule",
                      "partial","indeterminate","Independent oracle recorded expectations; combined computation and render verdict lives in related indicator/mode rows.",
                      f"{analyst}#L{n} | {refs(analyst,' '.join(c))}".rstrip(" |"))

route_re=re.compile(r'@\w+\.(get|post|put|delete|patch|websocket)\(\s*[\x22\x27]([^\x22\x27]+)')
app_dir = ROOT/"research_backend/app"
candidate_routes={}
for py in [ROOT/"tradeforge/api.py",*app_dir.glob("*.py")]:
    prefix="" if py.parent.name=="tradeforge" else "/research"
    source=py.read_text(encoding="utf-8-sig")
    router_prefix=re.search(r"APIRouter\([^)]*prefix\s*=\s*['\"]([^'\"]+)",source)
    for line,body in enumerate(source.splitlines(),1):
        match=route_re.search(body)
        if not match:
            continue
        method,path=match.groups()
        route_path=(router_prefix.group(1) if router_prefix and body.lstrip().startswith("@router.") else "")+path
        candidate_routes.setdefault((method.upper(),prefix+route_path),[]).append((py.relative_to(ROOT).as_posix(),line))
for row in rows:
    if row["category"]=="API operation":
        key=tuple(row["entry"].split(" ",1))
        refs_match=candidate_routes.get(key)
        if refs_match:
            row["evidence"]+=" | "+" | ".join(f"{src}#L{line}" for src,line in refs_match)


for suffix,intended,entry,req,src,parent,reason in [
    ("WATCHLIST-CSV","Export visible watchlist/depth rows as CSV","Terminal → Watchlist & Order Book → CSV","At least one visible quote/depth row","WatchlistMarketDepth.tsx#L88","UI-04","No receipt comparing visible symbols and actual CSV rows."),
    ("TRADE-CSV","Export the filtered trade journal period as CSV","Terminal → Trade Journal & Analytics → Export CSV","Completed trades in selected period","TradeJournalAnalytics.tsx#L226","UI-05","No populated-period row-scope or download reconciliation."),
    ("FROZEN-EVIDENCE-JSON","Download frozen arrival analysis and provenance JSON","Data Library → Recorded candle capture → Analytical evidence","Sealed recording and returned analytical evidence","ArrivalPanel.tsx#L136","UI-18","No genuine authoritative arrival capture downloaded."),
    ("HISTORICAL-ATTEMPT","Inspect historical attempt, accounting, activity and source evidence","Strategy Lab → Historical strategy evaluation → select run","Run with recorded evaluation attempts","HistoricalResearch.tsx#L175","UI-12","Backend run verified. Saved-run selectors and source navigation remain unverified in browser."),
    ("EVALUATOR-TRACE","Expand attempt bindings, activation evidence, temporal links and timeline","Strategy Builder → Strategy evaluator → select decision","Returned strategy decision with corresponding evidence","StrategyEvaluation.tsx#L164","UI-14","No populated browser trace and chart-source navigation comparison."),
    ("RECORDED-CHECKPOINT","Reopen recorded session layout, choose checkpoint, and inspect replay through UTC cutoff","Strategy Lab → Historical run → Recorded session and layout","Run with recorded quote session","RecordedReplay.tsx#L59","UI-13","Backend replay exercised. Browser checkpoint and layout round trip unverified."),
    ("BOOKMARK","Save frozen chart evidence bookmark and reopen exact cutoff","Terminal → Frozen replay → evidence bookmarks","Frozen session and selected candle","App.tsx#L716","UI-35","Browser FVG resume verified; distinct user bookmark path and storage not isolated."),
    ("INDICATOR-PAGES","Page older indicator engine evidence and select recorded event witness","Terminal → Indicators & layers → indicator detail","Enough indicator events for cursor","indicators.tsx#L453","UI-31","Real first-page evidence observed. Multi-page IDs and stale-cursor behavior unverified."),
    ("SNAPSHOT-LANES","Display archived snapshot lanes and linked source evidence","Terminal → frozen decision → snapshot details","Saved snapshot with matching lane witness","SnapshotDetails.tsx","UI-34","Backend pin tests exist; complete standalone surface with conditional lanes remains open."),
    ("MT5-SEARCH","Search provider instruments and select matching chart instrument","Terminal → MT5 instrument picker","Mounted broker inventory","App.tsx#L299","UI-02","Default instrument and some switches exercised; symbol search, no results and loading/error paths unverified."),
    ("CHART-JOURNAL","Show saved chart decisions and return to their exact original cutoff","Terminal → Journal inspector → chart decision","Saved chart journal entry","TerminalSurface.tsx#L31","UI-30","Learning Journal workflow reopened one record. The chart dock shortcut was not separately verified."),
    ("REVIEW-PACKAGE","Inspect immutable recorded review package and quote-linked source context","AI Review Center → frozen review package","Generated recorded package","RecordedPackageReview.tsx","UI-10","Backend workflow validates reviews. Browser rendering of original/correction and package detail unverified."),
]:
    write("UI-SUB-"+suffix,"UI surface","UI/settings",intended,entry,req,"source only","indeterminate",reason,"frontend/src/"+src,parent)

for id,label,d,a,u,effect,src,parent,storage in [
    ("page","Remember sidebar navigation","overview","Navigation section IDs","route","Restores active shell section; does not add browser history","App.tsx#L87","UI-01",None),
    ("terminal-tab","Remember terminal sub-tab","chart","chart, evidence, watchlist, journal","tab","Restores terminal tab in browser profile","App.tsx#L87","UI-02",None),
    ("preset-new-name","Rename workspace preset","Current preset name","Unique nonempty name up to 60 chars","text","Updates preset record name","WorkspacePresets.tsx#L117","SET-05","localStorage tradeforge.presets.v1"),
]:
    pref(parent,id,label,d,a,u,effect,src,storage=storage)

def form(group,key,label,default,domain,units,effect,src,prereq,where,storage="Transient React form state; settings are retained in the submitted record where supported",save="Apply or submit form",cov="source only",verdict="indeterminate",reason=""):
    write(f"FORM-{group}.{key}","operation input","UI/settings",label,where,prereq,cov,verdict,
          reason or "Control traced to source; this field was not isolated through validation, submission, persistence and its consumer.",
          "frontend/src/"+src,default=default,values=domain,units=units,scope=where,storage=storage,save=save,effect=effect)

for key,name,d,a,u,l,effect in [
    ("symbol","Symbol","EURUSD","EURUSD, GBPUSD, USDJPY, XAUUSD","instrument",1349,"Selects recorded candles and quotes"),
    ("timeframe","Timeframe","M5",frames,"frame",1310,"Selects candle aggregation"),
    ("source","Source","MT5","DEMO, MT5, MT5_SAVED, DUKASCOPY_SAVED","feed",1349,"Selects source provenance"),
    ("range","Candle date/time range","Blank","Valid UTC range with ordered endpoints","UTC",1309,"Limits candles eligible for calculation"),
    ("quote-dataset","Executable quote archive","None","Listed compatible BI5 quote dataset","dataset ID",1325,"Selects executable quotes"),
    ("slippage","Slippage","0","0–100 inclusive","bps per side",1352,"Applies slippage to fill price"),
    ("commission","Commission","0","0–100 inclusive","bps per side",1352,"Applies commission to trade return"),
    ("max-gap","Maximum quote gap","60","Integer 1–60","seconds",1352,"Rejects quote coverage beyond allowed gap"),
]:
    form("LAB",key,name,d,a,u,effect,f"App.tsx#L{l}","Strategy Lab and matching history","Strategy Lab → Research parameters")
for key,label,d,a,l in [
    ("version","Strategy version","Blank","Saved strategy version",150),("source","Frozen source","Blank","Packaged source or WORKSPACE",153),
    ("partitions","Workspace partition IDs","Blank","Dataset partition IDs; WORKSPACE only",157),
    ("warmup","Warm-up start","Blank","UTC date-time",158),("start","Evaluation start","Blank","UTC date-time",159),
    ("end","Evaluation end","Blank","UTC date-time",160),("rearm","Rearm policy","SINGLE_ATTEMPT","Supported policy options",161),
    ("alias","Required context alias","Blank","Existing context alias; multi-attempt mode",166),
    ("attempts","Maximum attempts","8","Integer 1–32; multi-attempt mode",167),
]:
    form("HIST",key,label,d,a,"UTC or ID / count as displayed","Defines admitted historical run and source bounds",f"HistoricalResearch.tsx#L{l}",
         "Saved eligible strategy and frozen partitions","Strategy Lab → historical evaluator")
for key,label,l in [("warmup","Warm-up starts",138),("start","Evaluation starts",139),("cutoff","Decision cutoff",141)]:
    form("EVAL",key,label,"Blank","Valid ordered UTC date-time","UTC","Bounds interval and last knowable evidence",f"StrategyEvaluation.tsx#L{l}",
         "Saved strategy and selected source","Strategy Builder → Strategy evaluator")
for key,label,l in [("from","Range start date",9),("until","Range end date",10),("from-time","Range start time",11),("until-time","Range end time",12)]:
    form("RANGE",key,label,"Existing selected range; otherwise blank date and midnight UTC for empty time","Valid UTC date/time; start before end","UTC date or time","Constrains saved source rows",f"SavedRange.tsx#L{l}",
         "Chart source supports saved ranges","Market Terminal → Bar Replay → Saved range","Transient until freeze; frozen into server replay session")
for key,label,d,domain,l in [
    ("month","Archive month","2025-11","Supported YYYY-MM",13),("session","Pinned monthly session","Manifest default","Manifest session identifiers",82)
]:
    form("MONTH",key,label,d,domain,"month or ID","Selects sealed month manifest and replay session",f"MonthReplay.tsx#L{l}","Installed month archive","Strategy Lab → Monthly archive replay")

for key,kind,src,parent,intended,prereq,d,option,storage in [
    ("TRADEFORGE_STORAGE","configuration","tradeforge/api.py#L32","BE-01","Select fixed-point catalog and default research storage","Folder accessible to API","storage (cwd); research config also resolves its root","Filesystem path","Process environment"),
    ("TRADEFORGE_DATA_DIR","configuration","research_backend/app/config.py#L8","BE-01","Override research SQLite, export, journal and market stores","Writable isolated folder","<storage>/research","Filesystem path","Process environment"),
    ("TRADEFORGE_MT5_TERMINAL","configuration","tradeforge/api.py#L33","BE-03","Point fixed-point MT5 adapter at installed terminal","Compatible authorized MT5 installation","Automatic provider discovery","Terminal path","Process environment"),
    ("TRADEFORGE_CANDLE_SHADOW_MANIFEST","feature flag","tradeforge/shadow_reads.py#L19","BE-04","Enable fixed-point candle shadow manifest and fallback comparison","Validated shadow manifest","Unset","Filesystem path","Process environment"),
    ("SMT-LEASE","job","research_backend/app/smt_monitor_lease.py","BE-13","Guard one armed SMT monitor owner and stale lease recovery","Armed paired monitor and shared store","","","Persistent lease"),
    ("PLAN-DRAFT","persistence","frontend/src/App.tsx#L1185","UI-07","Restore an unfinished plan draft and revision selector","Dirty draft in same browser profile","","","localStorage tradeforge.planner.draft.v1 / tradeforge.planner.revision.v1"),
    ("CHART-LEVELS","persistence","frontend/src/App.tsx#L491","UI-28","Load and save legacy chart levels through the chart editing handler","Chart source, symbol and timeframe","","","localStorage tf-levels:{source}:{symbol}:{timeframe}"),
    ("SCAN-PRESETS","persistence","frontend/src/smtScans.ts#L24","UI-06","Remember named scan presets as query records","Named existing scan","","","Browser localStorage"),
    ("OFFLINE-PARTIAL-EXIT","simulation engine","research_backend/app/offline_partial_exit.py","BE-30","Simulate partial exit under archived recorded execution","Frozen recipe, position, eligible quotes","","","Historical run result"),
    ("OFFLINE-FIRST-EXIT","simulation engine","research_backend/app/offline_first_exit.py","BE-30","Simulate first eligible exit path under recorded quotes","Frozen recipe, entered position, eligible quotes","","","Historical run result"),
    ("OFFLINE-MARKET-ENTRY","simulation engine","research_backend/app/offline_market_entry.py","BE-30","Resolve archived entry intent to an eligible bid/ask quote","Pinned intent and quote history","","","Historical run result"),
    ("STRATEGY-SOURCES","registry","research_backend/app/strategy_catalog.py","BE-27","Expose allowed source choices for strategy evaluation","Repository registry and registered partitions","","","Source registry and archive"),
    ("REVIEWED-ARCHIVE","importer","research_backend/app/reviewed_archives.py","BE-09","Validate reviewed local history artifact and publish receipt","Signed/verified manifest and registered source","","","Catalog and reviewed archive"),
    ("CAPTURE-MT5-CLI","importer","scripts/capture_nov25_mt5.py","BE-10","Capture a diagnostic pinned MT5 archive on explicit run","MT5 terminal and writable destination","","","Configured output archive"),
    ("MONTH-ARCHIVE-CLI","importer","scripts/month_archive.py","BE-31","Fetch, retry and resume archived UTC hours with receipts","Provider access and approved writable output path","","","Archive and receipts"),
    ("API-SCHEMA","platform surface","tradeforge/api.py#L30","BE-01","Expose framework API documentation/schema","Loopback FastAPI app","","",""),
]:
    applied = key in ("TRADEFORGE_STORAGE","TRADEFORGE_DATA_DIR","TRADEFORGE_CANDLE_SHADOW_MANIFEST")
    write("SYS-"+key,kind,"backend" if not src.startswith("frontend") else "UI/settings",intended,src,prereq,
          "partial" if applied else "source only","pass" if applied else "indeterminate",
          "Worker fixture or isolated environment exercised the named path; complete configuration/error envelope remains open." if applied else 
          "Source-derived distinct path. The linked capability evidence does not isolate this operation through its prerequisites and persisted outcome.",
          src,parent,d,option,"",kind,storage,"Set before startup" if kind in ("configuration","feature flag") else "",
          intended)

for row in rows:
    row["evidence"] = " | ".join(dict.fromkeys(row["evidence"].split(" | ")))
    for reference in row["evidence"].split(" | "):
        assert (ROOT/reference.split("#")[0]).is_file(), (row["id"],reference)

# The strategy editor creates these controls dynamically from the versioned API schema.
import sys
sys.path.insert(0, str(ROOT))
from research_backend.app.strategy_catalog import capability_catalog

strategy = capability_catalog(2)
constraints = {
    ("CRT","reference_frame"):"H1 only",
    ("CRT","reference_mode"):"aggregated only",
    ("CRT","include_context"):"false; use independent strategy conditions",
    ("STRUCTURE","algorithm_version"):"2 only",
    ("FVG","atr_multiple"):"0 only",
    ("ORDER_BLOCK","include_context"):"false; use independent strategy conditions",
}
for family,producer in strategy["indicators"].items():
    for key,schema in producer["parameters"].items():
        field=next((x for x in schema.get("anyOf",[]) if x.get("type")!="null"),schema)
        domain=constraints.get((family,key))
        if key=="history_bars":
            domain="2000 only; extended history is supplied by evaluator"
        if domain is None:
            if "enum" in field:
                domain=", ".join(map(str,field["enum"]))
            elif "const" in field:
                domain=str(field["const"])
            elif field.get("type")=="boolean":
                domain="true, false"
            else:
                domain=", ".join(f"{label} {field[attr]}" for label,attr in
                    (("min","minimum"),("exclusive min","exclusiveMinimum"),("max","maximum"),("max length","maxLength")) if attr in field)
                domain=domain or field.get("type","schema-constrained")
            if "anyOf" in schema:
                domain+="; nullable in editor"
        units = ("bps" if "bps" in key else "%" if "pct" in key else "bars" if any(x in key for x in ("bars","age","period","lookback")) else "schema value")
        write("STRAT-SET."+family+"."+key,"setting","UI/settings",
              "Set "+key.replace("_"," ")+" for "+family+" strategy dependency",
              "Strategy Builder → Indicator dependencies → "+family,
              "Add that dependency to an editable strategy draft","source only","indeterminate",
              "Control and effective validation traced to the capability schema. No isolated browser/configuration-to-evaluator comparison for this exact field.",
              "frontend/src/StrategyRules.tsx#L69 | research_backend/app/strategy_catalog.py#L188","UI-14",
              str(producer["defaults"].get(key,"Unset")),domain,units,"This strategy definition and producer dependency",
              "Server strategy definition version; indicators[].settings."+key,"Save strategy draft or revision",
              "Admits or rejects the parameter and changes dependency calculation for matching cases.")

for key,label,d,domain,u,l in [
    ("symbols","MT5 symbols","EURUSD, GBPUSD","Comma-separated eligible MT5 symbols","symbols",159),
    ("timeframe","Capture timeframe","M5","Listed capture timeframe","frame",160),
    ("market-hours","Market hours","forex_weekly","forex_weekly, continuous, unknown","mode",163),
    ("availability","Availability mode","LEGACY_RESEARCH","LEGACY_RESEARCH, STRICT_RECORDED, HISTORICAL_SIMULATION","mode",188),
    ("primary","Primary frozen evidence","Blank","Eligible frozen evidence record","ID",197),
    ("comparison","Comparison frozen evidence","Blank","Eligible comparison frozen record; nonlegacy mode","ID",211),
    ("primary-delay","Primary modeled delay","0","0–86400","seconds",217),
    ("comparison-delay","Comparison modeled delay","0","0–86400; comparison present","seconds",219),
    ("cutoff","As-of cutoff","Blank","Nonnegative UTC epoch seconds","seconds",222),
]:
    form("ARRIVAL",key,label,d,domain,u,"Controls UTC capture or frozen-analysis request",f"ArrivalPanel.tsx#L{l}",
         "Available capture terminal or frozen evidence, as applicable","Data Library → Recorded candle capture and readiness")
policy_src="frontend/src/StrategyPolicies.tsx"
for key,label,default,domain,unit,line in [
    ("instruments.primary.symbol","Primary symbol","Draft instrument scope","EURUSD, GBPUSD","instrument",15),
    ("instruments.primary.source","Primary source","Draft instrument scope","DUKASCOPY_SAVED, MT5_SAVED","feed",16),
    ("instruments.primary.price_basis","Primary basis","Draft instrument scope","BID, ASK, LAST_TRADE","basis",17),
    ("instruments.primary.modeled_delay_seconds","Primary modeled delay","0","0–86400","seconds",18),
    ("instruments.comparison.symbol","Comparison symbol","Other EURUSD/GBPUSD when added","EURUSD, GBPUSD","instrument",15),
    ("instruments.comparison.source","Comparison source","Copies primary when added","DUKASCOPY_SAVED, MT5_SAVED","feed",16),
    ("instruments.comparison.price_basis","Comparison basis","Copies primary when added","BID, ASK, LAST_TRADE","basis",17),
    ("instruments.comparison.modeled_delay_seconds","Comparison modeled delay","Copies primary when added","0–86400","seconds",18),
    ("availability_modes","Evaluation purpose","Historical simulation in new draft","HISTORICAL_SIMULATION, STRICT_RECORDED","mode",27),
    ("timeframes.context","Context timeframe","Draft timeframe","M1, M5","frame",29),
    ("timeframes.trigger","Trigger timeframe","Draft timeframe","M1, M5","frame",29),
    ("instruments.calendar.kind","Market calendar","Draft calendar","forex_weekly, continuous","mode",32),
    ("instruments.calendar.timezone","Calendar timezone","Draft calendar","IANA timezone; forex_weekly only","zone",35),
    ("instruments.calendar.sunday_open","Sunday open","Draft calendar","Valid wall time; forex_weekly only","HH:MM",37),
    ("instruments.calendar.friday_close","Friday close","Draft calendar","Valid wall time; forex_weekly only","HH:MM",37),
    ("attempt.context_mode","Context activation","Unspecified","LATCHED, CONTINUOUS","mode",67),
    ("attempt.expiry_origin","Expiry origin","CONTEXT_ACTIVATION upon activation","CONTEXT_ACTIVATION, SETUP_ACTIVATION","mode",72),
    ("attempt.candidate_limit","Candidate limit","32 upon activation","Integer 1–128","count",74),
    ("attempt.crt_reference_alias","Tracked CRT family","Unspecified","CRT reference evidence aliases","alias",76),
    ("trade_intent.role","Traded instrument","Unspecified","PRIMARY, COMPARISON if present","role",89),
    ("trade_intent.direction","Trade direction","Unspecified","LONG, SHORT","side",91),
    ("trade_intent.entry.kind","Entry intent","Unspecified","MARKET, LIMIT, STOP","mode",93),
    ("trade_intent.entry.price.value","Fixed absolute entry price","Unspecified","Nonnegative numeric; nonmarket entry","price",96),
    ("trade_intent.entry.price.basis","Fixed entry price basis","Selected traded instrument's basis","BID, ASK, LAST_TRADE","basis",100),
    ("trade_intent.earliest","Earliest execution","Unspecified","AFTER_CAUSAL_AVAILABILITY","mode",103),
    ("risk.account_risk_pct","Account risk per trade","Unspecified","0–2","%",115),
    ("risk.max_simultaneous_exposure_pct","Simultaneous exposure","Unspecified","0–100","%",115),
    ("risk.max_session_loss_pct","Session loss limit","Unspecified","0–100","%",116),
    ("risk.min_reward_risk","Minimum reward to risk","Unspecified","0–1000","ratio",116),
    ("risk.primary.instrument_limit","Primary instrument risk cap","Unspecified","0–100","%",119),
    ("risk.comparison.instrument_limit","Comparison instrument risk cap","Unspecified","0–100; comparison only","%",119),
    ("execution.price_basis","Execution price basis","Unspecified","BID, ASK, LAST_TRADE","basis",129),
    ("execution.intrabar","Intrabar ambiguity","Unspecified","REJECT_AMBIGUOUS, ADVERSE_FIRST","mode",131),
    ("execution.spread_bps","Spread","Unspecified","0–10000","bps",133),
    ("execution.slippage_bps","Slippage","Unspecified","0–10000","bps",133),
    ("execution.commission_bps","Commission","Unspecified","0–10000","bps",133),
    ("management.initial_stop.distance","Initial stop distance","Unspecified","Numeric; saved strategy validation applies","pips",138),
    ("management.target.multiple","Target","Unspecified","Numeric; saved strategy validation applies","R multiple",140),
    ("management.break_even_at_r","Break-even","Unspecified","Numeric; saved strategy validation applies","R multiple",142),
    ("management.trailing_pips","Trailing stop","Unspecified","Numeric; saved strategy validation applies","pips",144),
    ("management.partial_exit","Configure partial exit","Absent","Enable or remove","toggle",155),
    ("management.partial_exit.at_r","Partial exit threshold","0 when enabled","Numeric; saved strategy validation applies","R multiple",147),
    ("management.partial_exit.percent","Partial exit size","0 when enabled","Percentage; saved strategy validation applies","%",149),
    *((prefix+"."+key,label+" "+key,default,allowed,unit,line)
      for prefix,label,line in (("trade_intent.expiry","Order expiry",105),("management.time_exit","Time-based exit",157))
      for key,default,allowed,unit in (("unit","Unspecified","SECONDS, ELIGIBLE_BARS","unit"),
          ("count","1 after choosing unit","1–86400 seconds or 1–500 eligible bars","count"),
          ("timeframe","Trigger frame","M1, M5; eligible bars only","frame"))),
]:
    write("STRAT-POL."+key,"setting","UI/settings",label,"Strategy Builder → Evidence scope, attempt or policy",
          "Editable strategy draft and conditional parent selection where applicable","source only","indeterminate",
          "Source binding traced. No isolated runtime check changed this control, persisted its value and verified the evaluator consumer.",
          f"{policy_src}#L{line}","UI-14",default,domain,unit,"Per strategy definition",
          "Server definition version → "+key,"Save strategy draft or revision","Changes strategy scope, policy, validation or simulation")
event_comparison = "tradeforge-audit-evidence/comparison/README.md"
for row in rows:
    row.update(calculation="", rendering="", replay_timing="", readability="")
    if row["category"] in ("indicator family", "indicator mode"):
        if row["behavior"] == "pass":
            row["calculation"] = "pass for sampled comparisons"
            row["rendering"] = "observed in isolated mode or family; full visual scope indeterminate"
            row["replay_timing"] = "sampled cutoff pass; rewind/reload matrix incomplete"
            row["readability"] = "individual dense attribution indeterminate"
        else:
            row.update(calculation="indeterminate",rendering="indeterminate",replay_timing="indeterminate",readability="indeterminate")
        if row["id"] in ("IND-SMT", "IND-SMT-ONE"):
            row["rendering"] = "confirmed markers observed; provisional marks omitted"
            row["readability"] = "fail for candidate identification in the default legend (CHART-03)"
        if row["id"] in ("IND-SESSION-ASIA","IND-SESSION-LONDON","IND-SESSION-NY"):
            row["readability"] = "fail for consistent default hours across the session strip and indicator (CHART-02)"
        if row["id"] in ("IND-PREVIOUS-DAY-UNKNOWN","IND-PREVIOUS-WEEK-UNKNOWN","IND-PREVIOUS-WEEK","IND-PREVIOUS-WEEK-FOREX","IND-PREVIOUS-WEEK-CONTINUOUS"):
            row["coverage"] = "partial"
            row["calculation"] = "pass for withheld confirmation in sampled data"
            row["evidence_or_gap"] = "API did not authorize confirmed levels under the sampled insufficient or unknown conditions. Complete positive week and isolated unknown-schedule browser rendering remain open where applicable."
            row["evidence"] += " | " + event_comparison
        if row["id"] == "IND-ORDER-BLOCKS-CLOSE-MITIGATION":
            row["calculation"] = "pass for genuine close mitigation sampled at matched cutoffs"
            row["evidence"] += " | " + event_comparison
# Final retests update canonical IDs rather than duplicating previously indexed checks.
lookup={x["id"]:x for x in rows}
def reconcile(id, coverage, behavior, reason, *additional_evidence, **dimensions):
    row=lookup[id]
    row.update(coverage=coverage,behavior=behavior,evidence_or_gap=reason,**dimensions)
    row["evidence"]=" | ".join(dict.fromkeys([*row["evidence"].split(" | "),*additional_evidence]))

ui_add="tradeforge-audit-evidence/ui/supplement/"
ui_guide=ui_add+"README.md"
ui_input=ui_add+"strategy.json"
ui_saved=ui_add+"strategy-persistence.json"
ui_plan=ui_add+"plan-review.json"
for id,cov,verdict,detail in [
    ("UI-07","runtime exercised","pass","Valid browser-created plan saved. No order operation was part of this case."),
    ("UI-08","runtime exercised","pass","Saved and compared immutable revisions, restored unsaved revision on refresh, and verified CLOSED (100 USD, 2R) and CANCELLED persistence. Outcome dialog Escape did not close it."),
    ("UI-09","runtime exercised","fail","Open-plan ZIP exported and assessment imported; malformed JSON rejected. Closed plan remains selectable and enables export, which fails with 422 (UI-F05)."),
    ("UI-10","partial","pass","Assessment and exact original JSON bytes verified. Recorded replay package and duplicate-key correction need separate fixtures."),
    ("UI-14","partial","fail","All six dependency types rendered; invalid age 0 rejected and 3600 admitted, draft persistence, discard and immutable comparison exercised. A valid numeric literal gets sent as a string (UI-F04). Meaningful evaluator outputs remain unverified for these changed settings."),
]:
    reconcile(id,cov,verdict,detail,ui_guide,ui_input if id=="UI-14" else ui_plan)
for id,reason in [
    ("UI-SUB-REVIEW-PACKAGE","Quote-linked recorded package view still needs a recorded replay package from a separate qualifying fixture. Browser plan ZIP and original review JSON retests exercised the ordinary package."),
    ("UI-SUB-EVALUATOR-TRACE","Saved definitions reopened and compared. Trace rendering and chart navigation still need evaluator results from valid pinned archives and strategy policy."),
]:
    reconcile(id,"source only","indeterminate",reason,ui_guide)

payload={x["id"]:x for x in json.loads(read(ui_input))["fields"]}
persisted={x["id"]:x for x in json.loads(read(ui_saved))["checks"]}
assert len(payload)==57 and len(persisted)==47
failures={"STRAT-SET.CRT.history_bars","STRAT-SET.STRUCTURE.history_bars",
          "STRAT-SET.STRUCTURE.algorithm_version","STRAT-SET.FVG.history_bars"}
for id,field in payload.items():
    if id in persisted:
        evidence=persisted[id]
        assert evidence["expected"]==evidence["persisted"]
        reconcile(id,"runtime exercised","pass",
                  f"Browser changed {evidence['before']!r} to {evidence['expected']!r}; same typed value saved and reopened after refresh. Configuration path confirmed. Changed evaluator result remains unverified.",
                  ui_saved,ui_input,ui_guide)
    elif id in failures:
        isolated=id=="STRAT-SET.CRT.history_bars"
        reconcile(id,"runtime exercised" if isolated else "partial","fail",
                  ("Reselecting permitted numeric history 2000 sends a string and fails strict validation. " if isolated else
                   "The browser sends the selected numeric literal as a string; the same strict validator rejects it. ")+"UI-F04.",
                   ui_input,ui_guide)
    else:
        reconcile(id,"partial","indeterminate",
                  f"Generated control reached the submitted availability/configuration payload. The exact editor interaction was traced through the named field; an alternate valid saved value and changed evaluator result remain unverified.",
                  ui_input,ui_guide)

ind_supp="tradeforge-audit-evidence/comparison/supplement/"
event_api="tradeforge-audit-evidence/comparison/numerical-summary.json"
plotted="tradeforge-audit-evidence/evaluator/numerical-crosscheck.json"
swing_retest="tradeforge-audit-evidence/comparison/swing-retest.json"
for item in catalog:
    if item["period"] is None:
        continue
    parent="IND-"+item["id"].upper()
    for id in [parent,*[parent+"-P"+str(period) for period in (item["period"],5)]]:
        reconcile(id,"partial","pass",
                  "Independent numerical oracle matched the corresponding genuine archive API and actual renderer series or swing markers. Sampled cutoff sequences are matched. Greater period ranges, alternate feeds and complete restart/carryover coverage remain open.",
                  event_api,plotted,*([swing_retest] if parent=="IND-SWINGS" else []),
                  calculation="pass for sampled API values, timestamp and warm-up checks",
                  rendering="pass for settled renderer points or marker assertions",
                  replay_timing="pass in adjacent sampled cutoff sequences; full rewind/reload matrix remains open")
for id,scope in [
    ("IND-FAIR-VALUE-GAP-DISPLACEMENT","Directional middle-body 1.0 bps threshold returned 11 qualifying gaps out of 12."),
    ("IND-FAIR-VALUE-GAP-TICK-ATR","Declared tick and ATR thresholds matched independent results, including a missing tick metadata rejection."),
    ("IND-CANDLE-RANGE-THEORY-H4-D1","Nine aggregated H4/D1 release and geometry assertions matched. M15/H1 base bars were constructed from complete genuine M5 constituents."),
    ("IND-SMT-MISSING-PEER","Legacy caller-supplied candles produced no matched pair with an empty peer as expected."),
]:
    reconcile(id,"partial","pass",scope+" Browser rendering and replay transport for this supplemental configuration remain unverified.",
              ind_supp+"README.md",ind_supp+"results.json",
              calculation="pass for sampled genuine inputs and API result",rendering="indeterminate",
              replay_timing="pass for sampled API cutoffs only",readability="indeterminate")
reconcile("IND-CANDLE-RANGE-THEORY-NATIVE","partial","indeterminate",
          "Six prerequisites passed. Native calculations remain indeterminate because the inspected archive does not resolve the required M15/H1 base and immutable H4/D1 reference.",
          ind_supp+"README.md",ind_supp+"results.json",calculation="indeterminate; prerequisite checks pass")
for id,scope in [
    ("SET-17.market_structure.structure.ties","Strict and earliest tie handling matched across 12 HTTP results at six M5 cutoffs."),
    ("SET-17.order_blocks.ob.allow_choch","Enabled and disabled CHOCH produced expected differences for bullish and bearish candidates."),
    ("SET-17.order_blocks.ob.min_break","Near-threshold break distance suppressed the expected formation."),
    ("SET-17.order_blocks.ob.min_displacement","Near-threshold break-body displacement suppressed the expected formation."),
    ("SET-17.fair_value_gap.fvg.min_price","A 0.00013 absolute minimum left five of 12 formations."),
    ("SET-17.fair_value_gap.fvg.min_bps","A 1.1 bps minimum left five of 12 formations."),
    ("SET-17.fair_value_gap.fvg.min_ticks","Thirteen declared ticks left five formations; no formations with missing metadata."),
    ("SET-17.fair_value_gap.fvg.atr_multiple","Wilder ATR multiplier 0.45 left four of 12 formations and exact ATR values matched."),
    ("SET-17.fair_value_gap.fvg.displacement","Directional middle-body displacement setting matched the filtered formation count."),
    ("SET-17.fair_value_gap.fvg.min_body_bps","Directional middle-body cutoff at 1.0 bps matched the filtered formation count."),
    ("SET-17.fair_value_gap.tickSize.{source-symbol-feed-basis}.size","Declared 0.00001 tick size supported an independently verified thirteen-tick cutoff."),
]:
    reconcile(id,"partial","pass",scope+" API verifies the calculation consumer. Browser application, persisted change and reopen remain unverified.",
              ind_supp+"README.md",ind_supp+"results.json")
for id,scope in [
    ("IND-LEVELS","Expected UTC day extrema, eligibility and prior-week withholding matched. A positive complete week remains unverified."),
    ("IND-STRUCT-A","Pivot/break origin, prices and release matched on the genuine contiguous grid."),
    ("IND-STRUCT-B","Wick/close and strict/earliest ties matched at sampled cutoffs. Scheduled-closure divergence is open."),
    ("IND-LIQ-A","Five-bps pool geometry and candidate lifecycle matched after reconciling unresolved-candidate carry-forward."),
    ("IND-LIQ-B","One-bps pool geometry and threshold transition results matched."),
    ("IND-FVG-A","Genuine bearish formation and exact release matched."),
    ("IND-FVG-B","Genuine bullish formation and wick versus close revision matched."),
    ("IND-FVG-C","Equal-boundary near miss and sampled threshold gates matched."),
    ("IND-OB-A","Genuine break, origin, geometry, and lifecycle matched. Supplemented by bidirectional CHOCH and threshold checks."),
    ("IND-CRT-A","Aggregated H1 reference geometry and release matched; added H4/D1 API release comparisons matched."),
    ("IND-CRT-B","Fixed H1 sweep matched at its first knowable cutoff; native historical calculations remain open."),
    ("IND-SMT-A","Exact UTC matching and nominal zero-bar confirmation matched."),
    ("IND-SMT-B","One-bar confirmation and missing-peer negative control matched nominal rules. Strict recorded availability remains indeterminate."),
]:
    reconcile(id,"partial","pass",scope,event_comparison,ind_supp+"README.md",
              calculation="pass for matched raw-input API assertions",
              rendering="see related indicator mode; supplemental API checks do not attest rendering",
              replay_timing="pass at verified API cutoffs; complete browser rewind/reopen remains open",
              readability="see related indicator family and chart-first evidence")
chart_settings="tradeforge-audit-evidence/chart/settings-supplement/"
chart_dispositions=chart_settings+"dispositions.json"
chart_checks=json.loads(read(chart_dispositions))
assert len(chart_checks)==len({x["id"] for x in chart_checks})==69
for check in chart_checks:
    row=lookup[check["id"]]
    prior=row["evidence_or_gap"]
    supplemental_api=any("comparison/supplement/results.json" in entry for entry in row["evidence"].split(" | "))
    reason=f"On the genuine frozen browser window, applied {check['applied']!r}. {check['reason']}"
    if supplemental_api:
        reason += " Earlier independent API scope: "+prior.split(" API verifies the calculation consumer.")[0]
    reconcile(check["id"],check["coverage"],check["behavior"],reason,chart_dispositions,
              chart_settings+"README.md",chart_settings+check["evidence"])
routes_latest="tradeforge-audit-evidence/backend/route-coverage.csv"
route_updates=list(csv.DictReader(read(routes_latest).splitlines()))
assert len(route_updates)==166
for line,update in enumerate(route_updates,2):
    id=update["Operation ID"]
    assert lookup[id]["entry"]==update["Method"]+" "+update["Entry path"]
    artifacts=["tradeforge-audit-evidence/backend/"+x.strip() for x in update["Evidence"].split(";") if x.strip()]
    reconcile(id,update["Coverage"],update["Behavior"],
              f'{update["Disposition"]} Observed statuses: {update["Observed statuses"] or "none"}.',
              f"{routes_latest}#L{line}",*artifacts)

surface_latest="tradeforge-audit-evidence/ui/final-surfaces/README.md"
surface_updates=list(md(surface_latest,r"UI-(?:\d+|SUB-[A-Z0-9-]+)"))
assert len(surface_updates)==15
for line,(id,classification,notes) in surface_updates:
    coverage="runtime exercised" if classification.lower().startswith("runtime exercised") else "partial"
    verdict="indeterminate" if "indeterminate" in classification.lower() else "pass"
    reconcile(id,coverage,verdict,notes,f"{surface_latest}#L{line}",*refs(surface_latest,notes).split(" | "))

workspace_latest="tradeforge-audit-evidence/ui/workspace-settings/inventory-updates.csv"
workspace_updates=list(csv.DictReader(read(workspace_latest).splitlines()))
assert len(workspace_updates)==34 and len({x["id"] for x in workspace_updates})==34
for line,update in enumerate(workspace_updates,2):
    reconcile(update["id"],update["coverage"],update["behavior"],update["evidence_or_gap"],
              f"{workspace_latest}#L{line}",update["evidence"],"tradeforge-audit-evidence/ui/workspace-settings/README.md")
policy_latest="tradeforge-audit-evidence/workflow/policy-settings/policy-settings.csv"
policy_updates=list(csv.DictReader(read(policy_latest).splitlines()))
assert len(policy_updates)==49 and len({x["id"] for x in policy_updates})==49
for line,update in enumerate(policy_updates,2):
    reconcile(update["id"],update["coverage"],update["behavior"],
              f'{update["observed_scope"]}. Expected {update["expected"]}, saved {update["saved"]}, reopened control {update["reopened_control"]}. {update["consumption_reason"]}',
              f"{policy_latest}#L{line}","tradeforge-audit-evidence/workflow/policy-settings/README.md",
              "tradeforge-audit-evidence/workflow/policy-settings/receipt.json")

week="tradeforge-audit-evidence/comparison/week/README.md"
week_eval="tradeforge-audit-evidence/evaluator/week.md"
for id in ("IND-PREVIOUS-WEEK","IND-PREVIOUS-WEEK-FOREX","IND-LEVELS"):
    reconcile(id,"partial","pass",
              "Two externally calibrated MT5 H1 BID inputs supplied 120/120 scheduled UTC slots; 16 genuine engine comparisons and independent frontier arithmetic matched. Ordinary as-imported labels returned SCHEDULE_MISMATCH and withheld confirmation. Positive chart rendering and in-product timestamp normalization remain unverified.",
              week,week_eval,calculation="pass for normalized genuine prior-week extrema, release and raw-label guard",
              rendering="indeterminate for a positive prior-week plot",replay_timing="pass for sampled API cutoffs",
              readability="indeterminate for positive weekly evidence in normal chart workspace")
row=lookup["SET-17.previous_week.schedules.{source-symbol-feed-basis}.kind"]
row["evidence"]+=" | "+week+" | "+week_eval
row=lookup["IND-SMT-STRICT"]
row["evidence"]+=" | "+week
row["evidence_or_gap"]="Search across 84 arrival-manifest SQLite catalogs and inspected WAL uncovered no genuine recorded arrival data for the matched window. Strict recorded calculation stays indeterminate."

remaining="tradeforge-audit-evidence/chart/remaining-settings/"
remaining_path=remaining+"dispositions.json"
if (ROOT/remaining_path).is_file():
    remaining_updates=json.loads(read(remaining_path))
    assert len(remaining_updates)==len({x["id"] for x in remaining_updates})
    for update in remaining_updates:
        id=update["id"]
        row=lookup[id]
        extra=[remaining_path]
        if (ROOT/(remaining+"README.md")).is_file():
            extra.append(remaining+"README.md")
        if isinstance(update.get("evidence"),str):
            candidate=remaining+update["evidence"]
            if (ROOT/candidate).is_file():
                extra.append(candidate)
        if row["coverage"]=="runtime exercised" and update["coverage"]!="runtime exercised":
            row["evidence"]=" | ".join(dict.fromkeys([*row["evidence"].split(" | "),*extra]))
        else:
            reconcile(id,update["coverage"],update["behavior"],update.get("reason") or update["evidence_or_gap"],*extra)
for id,scope,name in [
    ("IND-ORDER-BLOCKS-CLOSE-MITIGATION","Independent genuine close-based depth matched and the isolated browser mitigation control changed the active-zone lifecycle at the tested cutoff.","events-observations.json"),
    ("IND-ORDER-BLOCKS-CONTEXT","The normal browser shared-policy mode resolved baseline dependencies even with the related overlays hidden; a full context classification case remains unverified.","events-observations.json"),
    ("IND-CANDLE-RANGE-THEORY-CONTEXT","Shared context correctly exposed dependency unavailability where prior-level schedule authority was unknown. A positive linked context calculation and every invalidation geometry remain unverified.","crt-observations.json"),
]:
    old=lookup[id]
    reconcile(id,"partial","pass" if id=="IND-ORDER-BLOCKS-CLOSE-MITIGATION" else "indeterminate",
              scope,chart_settings+name,chart_settings+"README.md",
              rendering="verified at the sampled cutoff" if id=="IND-ORDER-BLOCKS-CLOSE-MITIGATION" else "indeterminate for positive linked context",
              calculation=old["calculation"])
if (ROOT/remaining_path).is_file():
    smt=lookup["IND-SMT-NONZERO-MATCH"]
    smt["coverage"]="partial"
    smt["evidence"]+=" | "+remaining+"smt-observations.json"
    smt["evidence_or_gap"]="The browser and pinned replay propagated the two-bar matching input. A genuinely noncoincident pivot pair with independently matched output remains unverified."
lab_receipt="tradeforge-audit-evidence/backend/recorded-backtest.json"
replay_receipt="tradeforge-audit-evidence/workflow/archived-pass.json"
arrival_receipt="tradeforge-audit-evidence/ui/final-surfaces/arrival-export.json"
evaluator_receipt="tradeforge-audit-evidence/backend/strategy-evaluator.json"
recorded_review="tradeforge-audit-evidence/ui/final-surfaces/recorded-review.json"
for group,keys,cov,why,artifacts in [
    ("LAB",("symbol","timeframe","source","quote-dataset","slippage","commission"),"partial",
     "The observed Strategy Lab result exposed the exact genuine archive selection, quote source and effective cost inputs, with independently reconciled fills. Alternate UI values and browser re-open were not individually tested.",(lab_receipt,)),
    ("LAB",("max-gap",),"partial",
     "The genuine run recorded its quote-gap policy and selected execution window. This check did not isolate changes to the maximum quote gap through the browser.",(lab_receipt,)),
    ("RANGE",("from","until","from-time","until-time"),"runtime exercised",
     "The genuine saved range controls established the frozen chart extent and reproduced the intended decision candle after an application restart. Invalid intervals and the same control in Strategy Lab remain outside this case.",(replay_receipt,)),
    ("HIST",("version","source","partitions","warmup","start","end","rearm"),"partial",
     "Pinned strategy evaluator and historical runs consumed the indicated version or boundary in the scoped recipe, and unsupported admission cases were rejected. Browser controls and independent alternate field checks remain incomplete.",(evaluator_receipt,)),
    ("EVAL",("warmup","start","cutoff"),"partial",
     "Canonical browser and paired evaluator traces used pinned bounds, reproduced exact decision evidence at the chosen cutoff, and reconstructed an earlier result. Individual invalid interval combinations remain unverified.",(evaluator_receipt,"tradeforge-audit-evidence/coordinator/browser-default.log")),
    ("ARRIVAL",("availability","primary","cutoff"),"runtime exercised",
     "Both desktop sizes applied the named frozen-analysis input and matched the exported JSON to the exact API truth, pin and cutoff. Strict recorded mode is still unverified with genuine arrivals.",(arrival_receipt,)),
    ("ARRIVAL",("market-hours","primary-delay"),"partial",
     "Historical Simulation used a forex_weekly market calendar and zero delay on checked genuine data; alternate input effect was not isolated.",(arrival_receipt,)),
    ("MONTH",("month","session"),"partial",
     "Genuine recorded monthly replay produced and reopened two distinct frozen review packages with exact quote witnesses. Selection coverage remains limited to the pinned month and sessions.",(recorded_review,)),
]:
    for key in keys:
        reconcile(f"FORM-{group}.{key}",cov,"pass",why,*artifacts)
rolling_api="tradeforge-audit-evidence/comparison/rolling/README.md"
rolling_browser="tradeforge-audit-evidence/chart/rolling/"
reconcile("IND-CANDLE-RANGE-THEORY-ROLLING","partial","pass",
          "Thirty-six sealed engine comparisons and 27 attached normal-chart geometry/cutoff checks matched on genuine EURUSD BID M5. Cap two and cap three replaced the oldest active H1 on the correct close, a fixed 00:00 reference did not roll, and clipped history withheld the incomplete first hour. Step past 04:00, rewind to 03:55, and advance again restored the exact active sets. Broader source and recorded-arrival timing remain open.",
          rolling_api,rolling_browser+"README.md",rolling_browser+"boundary-step-observations.json",
          calculation="pass for 36 sealed genuine API cases",
          rendering="pass for 27 actual chart geometry and cutoff checks",
          replay_timing="pass at the 04:00 cap replacement through step backward and forward",
          readability="ranges and midpoints visible; use evidence detail for exact limits, release time and overlap ownership")
unpaired="tradeforge-audit-evidence/coordinator/recorded-retest-unpaired.log"
switch="tradeforge-audit-evidence/ui/final-surfaces/source-switch.json"
crt_replay="tradeforge-audit-evidence/chart/replay-crt.log"
confluence_replay="tradeforge-audit-evidence/chart/replay-confluence.log"
for id,note,artifacts in [
    ("WF-04","With the waiter bound to primary and SMT set to None before replay, the recorded-source diagnostic passed all 100 layout/dispose cycles and original saved/reopened image assertions. The ordinary suite caught a legitimate missing-peer 404 first; this unpaired diagnostic does not certify paired cycling.",(unpaired,switch)),
    ("UI-02","A recorded-source retest showed that the first 404 was from an unavailable GBPUSD peer, then the EURUSD primary restored 12 pinned bars. Binding the primary and disabling SMT before replay passed all 100 layout/dispose cycles and the original image assertions. The four-pane simultaneous visibility failure still stands.",(unpaired,switch)),
    ("UI-35","Genuine dedicated CRT and confluence figures were exercised through initial and restart phases, including remembered manual selection and reopening the older exact saved confluence receipt. Remaining conditional authority combinations are outside this test.",(crt_replay,confluence_replay)),
    ("BE-21","A genuine recorded diagnostic validated saved/reopened recorded evidence after 100 cycles with SMT disabled before replay and the source waiter bound to primary. Paired cycling is not covered by this diagnostic.",(unpaired,switch)),
    ("BE-22","Dedicated genuine CRT and confluence initial and restart phases passed. Coverage remains scoped to those recorded archive inputs and cases.",(crt_replay,confluence_replay)),
    ("SET-18.replay-crt-selected.{session}.{pane}","A dedicated genuine browser and API restart also exercised cold CRT evidence recomputation and manual selection.",(crt_replay,)),
    ("SET-18.replay-confluence-selected.{session}","A dedicated genuine browser and API restart reopened the exact older confluence receipt.",(confluence_replay,)),
]:
    row=lookup[id]
    reconcile(id,row["coverage"],row["behavior"],row["evidence_or_gap"]+" "+note,*artifacts)
for id in ("BE-04","BE-13","BE-17","BE-25"):
    row=lookup[id]
    row["evidence"]+=" | tradeforge-audit-evidence/backend/pytest-combined.json"
for row in rows:
    assert row["id"] in lookup and row["prerequisites"] and row["evidence_or_gap"]
    for reference in row["evidence"].split(" | "):
        assert (ROOT/reference.split("#")[0]).is_file(), (row["id"],reference)
counts={}
for row in rows:
    counts.setdefault(row["category"],{"coverage":Counter(),"behavior":Counter(),"total":0})
    counts[row["category"]]["total"]+=1
    counts[row["category"]]["coverage"][row["coverage"]]+=1
    counts[row["category"]]["behavior"][row["behavior"]]+=1
    assert row["coverage"] in ("runtime exercised","partial","source only","blocked","unreachable"),row
    assert row["behavior"] in ("pass","fail","indeterminate"),row
assert len({r["id"] for r in rows})==len(rows), [id for id,c in Counter(r["id"] for r in rows).items() if c>1]
with (OUT/"inventory.csv").open("w",encoding="utf-8",newline="") as out:
    writer=csv.DictWriter(out,list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
(OUT/"counts.json").write_text(json.dumps(counts,indent=2)+"\n",encoding="utf-8")
print(json.dumps({k:v["total"] for k,v in counts.items()}))













