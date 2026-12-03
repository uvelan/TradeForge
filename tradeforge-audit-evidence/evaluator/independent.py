import csv,json,lzma,struct,sys
from pathlib import Path
from decimal import Decimal as D
sys.path.insert(0,str(Path.cwd()))
from research_backend.app.backtest import breakout_backtest
base=Path('tradeforge-audit-evidence')
rows=[dict(time=r['Etc/UTC'],**{k.lower():float(r[k]) for k in ('Open','High','Low','Close')}) for r in csv.DictReader(open('storage/tf-i08e-source/EURUSD_2026-11-16_M1_BID.csv'))]
a=rows[91:116]
print('Expiry: engine',breakout_backtest(a)['trades'][0], 'first12 high',max(x['high'] for x in a[3:15]),'12th close',a[14]['close'],'13th high',a[15]['high'])
a=rows[2:27]
print('Opening breakout: prev high',a[0]['high'],'signal close',a[1]['close'],'entry',a[2]['open'],'engine',breakout_backtest(a)['trades'][0])
r=json.loads((base/'workflow/paper-receipt.json').read_text())
raw=list(struct.iter_unpack('>IIIff',lzma.decompress(Path('storage/t06-input/13h_ticks.bi5').read_bytes())))
pnl=0
for e in r['events']:
 t=e['event']; q=t['order']; ref=e['quote']; ms,ask,bid,*_=raw[ref['source_order']]; assert (ms+1763038800000,ask,bid)==(ref['time_ms'],ref['ask_units'],ref['bid_units']); px=ask if q['side']=='BUY' else bid; assert t['price_units']==px; pnl+=px*q['quantity_units']*(-1 if q['side']=='BUY' else 1); print(e['request']['kind'],q['quantity_units'],px)
print('Flat cash change USD',D(pnl)/100000)
from datetime import datetime
from research_backend.app.indicators import Bar
from research_backend.app.smt import detect_smt
def bars(symbol):
    data=json.loads((base/f'analyst/nov13-{symbol}-m5-source.json').read_text())
    return [Bar(**{**r,'time':int(datetime.fromisoformat(r['time']).timestamp())}) for r in data]
left,right=bars('eurusd'),bars('gbpusd')
for clock in ('09:00','09:05','09:10','09:25','09:30','09:35'):
    cutoff=int(datetime.fromisoformat('2026-11-13T'+clock+':00Z').timestamp())
    events=detect_smt([b for b in left if b.time+300<=cutoff],[b for b in right if b.time+300<=cutoff],3,300,alignment_bars=0,confirmation_bars=1)
    print('SMT',clock,[(e['direction'],e['status']) for e in events if e['transitions'][-1]['time']==cutoff],'current candidates',sum(e['status']=='SMT_CANDIDATE' for e in events),'chart-filtered candidates',sum(e['status']=='SMT_CANDIDATE' and e['confirmed_at'] is not None for e in events))
