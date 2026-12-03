from pathlib import Path
import csv
import hashlib
import json
p=Path('storage/tf-i08e-source/GBPUSD_2026-11-10_M1_BID.csv')
with p.open() as src:
 rows=list(csv.DictReader(src))
bars=[]
for minute in ('03:10','03:15','03:20'):
 hr, m=map(int,minute.split(':'))
 times={f'{hr:02d}:{x:02d}' for x in range(m,m+5)}
 raw=[r for r in rows if r['Etc/UTC'][11:16] in times]
 bars.append({'bar':minute, 'open':float(raw[0]['Open']), 'high':max(float(r['High']) for r in raw), 'low':min(float(r['Low']) for r in raw), 'close':float(raw[-1]['Close']),'source_candles':raw})
print(json.dumps({'source':str(p),'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'bars':bars,'rule_case':'A high below C low, but B closed below B open'},indent=2))
