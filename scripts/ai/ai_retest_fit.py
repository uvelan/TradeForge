"""Direct retest challenger independent of the twelve original pattern flags."""
import numpy as np
import pandas as pd

from scripts import ai_chart_fit as charts, ai_features as ft, ai_opportunities as op, ai_search as search
from scripts.ai_execution import HOLD

PENALIZE_GAPS = True
LEARNERS = (('retest',0), ('retest',1))
fit = charts.fit
decisions = charts.decisions


def load_data(root,index,symbols):
    parts = []
    for n,symbol in enumerate(symbols):
        t,d = ft.history(root,index,symbol)
        peer = ft.history(root,index,op.PEERS[symbol])
        evidence = charts.observations(symbol,t,d)
        # A shared entry chart trades only once, using the same tie-break as live.
        evidence = evidence.sort_values('momentum',ascending=False,kind='stable')
        evidence = evidence.drop_duplicates(['minute','pair'])
        for pair,selected in evidence.groupby('pair'):
            width = ft.PAIRS[pair][1]
            side = selected.set_index('minute').buy.astype('int8')*2-1
            frame = op.opportunities(symbol,n,pair,t,d,*peer,search.COSTS,0,
                                     balanced=True,retests=side)
            if frame is None or frame.empty:
                continue
            rows = search.executable_rows(frame,t,d,n,symbol)
            if rows.empty:
                continue
            for mode in (0,1):
                outcomes = op.outcomes(symbol,t,d,rows,width,search.COSTS,mode)
                for col in ('net_r','net_bps','reason','held','tie'):
                    rows[col+str(mode)] = outcomes[col]
            rows['deadline'] = rows.minute+HOLD[width]
            parts.append(rows.merge(selected,on=['minute','pair','buy'],validate='one_to_one'))
        print(symbol,len(evidence),'direct retests',flush=True)
    return charts.encode(search.with_peers(root,index,symbols,parts))
