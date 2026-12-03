import json, collections
from datetime import datetime,timezone
from pathlib import Path
p=Path('tradeforge-audit-evidence/comparison/week')
iso=lambda t: datetime.fromtimestamp(t,timezone.utc).isoformat()
lo=int(datetime.fromisoformat('2026-11-09T00:00:00Z').timestamp()); hi=lo+7*86400
for source in json.load(open(p/'mt5-imports.json')):
 rows=[(r['time']-7200,r) for r in source['rows'] if lo<=r['time']-7200<hi]
 high=max(rows,key=lambda z:z[1]['high']);low=min(rows,key=lambda z:z[1]['low'])
 print(source['symbol'],len(set(t for t,_ in rows)),collections.Counter(datetime.fromtimestamp(t,timezone.utc).strftime('%a') for t,_ in rows),high[1]['high'],iso(high[0]),low[1]['low'],iso(low[0]))
 print('after excluding Sunday',min(r['low'] for t,r in rows if t<hi-86400))
obs=json.load(open(p/'observed.json'));print('matched',sum(r['expected']==r['observed'] for r in obs),len(obs))
p=Path('tradeforge-audit-evidence/chart/settings-supplement')
d=json.load(open(p/'dispositions.json'));print('unique settings',len({r['id'] for r in d}),collections.Counter(r.get('behavior') for r in d))
x=json.load(open(p/'scoping-retest-observations.json'))[0]['value']
for k in ('initial','reopened'):
 print(k,[[(v[0],v[1],v[2]) for pane in chart for v in pane if v[0] in ('SMA','EMA')] for chart in x[k]])
