import json
from datetime import datetime
from pathlib import Path
from collections import Counter
base=Path('tradeforge-audit-evidence')
load=lambda p:json.loads((base/p).read_text())
expected=load('analyst/numerical-expectations.json')
observed=load('chart/observer/numerical-observations.json')
retakes = [r for source in ('targeted','evaluator') for r in load(f'chart/observer/{source}-observations.json') if r['topic'] in {x['topic'] for x in observed} and 'variant' in r['value']]
def identity(r):
 return (r['topic'],r['value'].get('variant'),r['value'].get('cutoff'))
observed=list({identity(r):r for r in observed+retakes}.values())
rows=[]
for r in observed:
 t=r['topic'].upper()
 if 'variant' not in r['value']:continue
 v=r['value']; keys=[k for k in expected if k.startswith('IND-'+t+'-')]
 key=next(k for k in keys if k.endswith('-P5')==(v['variant']=='P5'))
 cutoff=int(datetime.fromisoformat(v['cutoff']).timestamp())
 for title,points in expected[key].items():
  wanted=next((p for p in points if int(datetime.fromisoformat(p['closed_by_utc']).timestamp())==cutoff),None)
  if wanted is None:continue
  s=next((s for pane in v['drawn']['chart'] for s in pane if s['title']==title),None)
  actual=s['tail'][-1] if s and s['tail'] else {}
  number=wanted['value']
  stamp=int(datetime.fromisoformat(wanted['open_utc']).timestamp())
  if t=='SWINGS':
   origin=int(datetime.fromisoformat(wanted['anchor_utc']).timestamp()) if wanted['anchor_utc'] else None
   hits=[m for m in v['drawn'].get('markers',[]) if m['text']==title and m['time']==origin]
   if number is None:
    period=int(key.split('-P')[-1])
    new=[m for m in v['drawn'].get('markers',[]) if m['text']==title and m['time']==stamp-period*300]
    verdict='matched absent new marker' if not new else 'unexpected new marker'
   else:
    actual=hits[-1] if hits else {}
    verdict='matched' if actual and abs(float(number)-actual['price'])<1e-9 else 'missing marker'
  elif number is None: verdict='expected empty' if not actual else 'inspect sparse series'
  elif not actual: verdict='missing series'
  elif actual.get('time')!=stamp: verdict='time differs'
  elif abs(float(number)-actual['value'])>max(1e-9,1e-7*abs(float(number))):verdict='value differs'
  else:verdict='matched'
  rows.append(dict(case=key,cutoff=v['cutoff'],title=title,expected=number,actual=actual,verdict=verdict))
(base/'evaluator/numerical-crosscheck.json').write_text(json.dumps(rows,indent=2))
print(len(rows),Counter(r['verdict'] for r in rows))
print(Counter((r['case'],r['verdict']) for r in rows if r['verdict'] not in ('matched','expected empty')))
