"""Self-contained, local, read-only view of the diagnostic book."""
from datetime import UTC, datetime
from html import escape
from pathlib import Path

from scripts.ai_top_down import label


def stamp(ms):
    return datetime.fromtimestamp(ms/1000, UTC).strftime('%d %b %H:%M:%S')


def table(headings, rows):
    header = ''.join(f'<th>{escape(s)}</th>' for s in headings)
    body = ''.join('<tr>'+''.join(f'<td>{escape(str(v))}</td>' for v in row)+'</tr>' for row in rows)
    return f'<div><table><thead><tr>{header}</tr></thead><tbody>{body}</tbody></table></div>'


def number(value):
    return '—' if value is None else f'{value:+.4f}'


def chart_report(scan):
    reasons = dict(DATA_GAP='Incomplete candles', WAIT_MOMENTUM='Waiting for momentum',
                   WAIT_CONFIRMATION='Waiting for confirmation', BIAS_LOST='Momentum changed',
                   WAIT_RETEST='Waiting for rejection', USED='Trigger passed',
                   INVALIDATED='Area broken', CONFLICT='Opposing signals', LEFT_ZONE='Price left area')
    selected = {row['symbol']:row['state'] for row in scan['models'].values() if 'symbol' in row}
    def detail(route):
        side = '—'
        if 'momentum' in route:
            side = ('Long' if route['buy'] else 'Short')+f" {route['momentum']:+.2f}×"
        area = '—'
        if 'zone' in route:
            area = f"{route['lower']/100000:.5f} – {route['upper']/100000:.5f}"
        if route.get('selected'):
            action = selected[route['symbol']].replace('_',' ').capitalize()
        elif route.get('filter'):
            action = route['filter'].replace('_',' ').capitalize()
        elif 'score' in route:
            action = 'Another setup ranked higher'
        else:
            action = reasons.get(route['state'],'No qualifying model signal')
        return [label(route['path']), side, route.get('zone','—'), area, action,
                route.get('strategy','—'), number(route.get('score'))]
    def priority(route):
        return (bool(route.get('selected')), route['state']=='READY', route['state']=='WAIT_RETEST',
                'zone' in route, route['state']=='WAIT_CONFIRMATION', abs(route.get('momentum',0)))
    headings = ['Market','Charts','Momentum','Confirmation','Price area','Decision','Pattern','Score']
    rows, all_rows = [], []
    for symbol, routes in scan['setups'].items():
        rows.append([symbol,*detail(max(routes,key=priority))])
        all_rows.extend([symbol,*detail(route)] for route in routes)
    return (f"<h2>Top-down scan · {stamp(scan['decided_ms'])} UTC</h2>"
            "<p>Momentum, confirmation and entry charts for each market. Momentum shows the net move "
            "in average candle ranges. While waiting, the table shows the most advanced setup.</p>"
            +table(headings[:6],(row[:6] for row in rows))
            +'<details><summary>Compare all chart combinations</summary>'+table(headings,all_rows)+'</details>')


def report(book):
    scans, trades = book['scans'], book['trades']
    status = book['status'].replace('_', ' ').capitalize()
    updated = int(book['updated_ms'])
    active = status not in ('Stopped', 'Interrupted')
    refresh = '<meta http-equiv="refresh" content="10">' if active else ''
    content = f"""<!doctype html><html lang="en"><meta charset="utf-8">{refresh}
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>TradeForge · Paper session</title>
<style>
body{{margin:5vh auto;padding:0 4vw;max-width:1050px;background:#101923;color:#e2ecf5;
font:15px/1.55 system-ui;font-variant-numeric:tabular-nums}}
h1{{font-size:28px;margin:6px 0}}h2{{font-size:18px;margin:28px 0 10px}}b{{color:#74e3cd}}
p,th{{color:#afc4d7}}div{{overflow:auto}}table{{width:100%;border-collapse:collapse}}
td,th{{white-space:nowrap;text-align:left;padding:10px 12px;border-bottom:1px solid #324456}}
th{{background:#192636;font-weight:500}}small{{color:#ffce85}}
summary{{color:#74e3cd;cursor:pointer;padding:12px 0}}
</style><body><b>TradeForge &nbsp; / &nbsp; MetaQuotes-Demo</b>
<h1>Forex and metals paper session</h1>
<small>Research only · No broker orders · Validation unchanged</small>
<p><b id="health">{escape(status)}</b> · Updated {stamp(updated)} UTC · Session ends {stamp(book['end_ms'])} UTC</p>
<p>{len(scans)} scans this week · {sum('entry' in r for r in trades)} paper fills ·
{sum(r['state']=='OPEN' for r in trades)} open · {sum(r.get('net_r',0) for r in trades):+.2f}R realized
· {sum(r['state']=='UNPRICED' for r in trades)} unpriced</p>"""
    if active:
        content += f"""<script>if(Date.now()-{updated}>45000)
document.getElementById('health').textContent='Stale update · Check runner';</script>"""
    if scans and scans[-1].get('setups'):
        content += chart_report(scans[-1])
    content += '<h2>Paper orders this week</h2>'
    if trades:
        content += table(['Decision UTC', 'Model', 'Market', 'State', 'Entry', 'Stop', 'Target', 'Exit', 'Net R'],
                         ([stamp(r['decided_ms']), r['model'], r['symbol']+(' long' if r['buy'] else ' short'),
                           r['state'].capitalize(), *[f'{r[k]/100000:.5f}' if k in r else '—'
                           for k in ('entry', 'stop', 'target', 'exit')], number(r.get('net_r'))]
                          for r in reversed(trades)))
    else:
        content += '<p>No paper orders yet.</p>'
    content += '<h2>Recent decisions</h2><p>Scores must meet the saved cutoff and exceed the rolling floor. Both are measured in units of initial risk (R). Pending orders require a later quote.</p>'
    if scans:
        content += table(['UTC', 'Model', 'Market', 'Setup', 'Score', 'Cutoff', 'Floor', 'Decision'],
                         ([stamp(scan['decided_ms']), name, row.get('symbol', '—'), row.get('strategy_name', '—'),
                           number(row.get('score')), number(row['cutoff']), number(row.get('floor')),
                           row['state'].replace('_', ' ').capitalize()]
                          for scan in reversed(scans[-10:]) for name, row in scan['models'].items()))
    return content+'</body></html>'


def publish_report(folder: Path, book):
    tmp = folder/'paper.html.tmp'
    tmp.write_text(report(book), encoding='utf8')
    tmp.replace(folder/'paper.html')
