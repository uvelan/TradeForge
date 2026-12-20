"""Build versioned executable setup examples. No tick feeds are combined."""
from dataclasses import asdict
from datetime import timedelta
import json
import numpy as np
import pandas as pd

from scripts import ai_features as ft
from scripts.ai_history import ROOT, digest, save
from scripts.ai_execution import Costs, CUTOFF, HOLD
from scripts.ai_opportunities import opportunities, outcomes, PEERS
from scripts.ai_train import GROUPS, EPOCH, split_times

SAMPLING='training-only-v1'


def generate(root,index,symbol,symbol_id,validation,costs,directory,*,balanced=False):
    t,d = ft.history(root,index,symbol)
    pt,pdta = ft.history(root,index,PEERS[symbol])
    chunks = []
    for pair,(_,width) in enumerate(ft.PAIRS):
        frame = opportunities(symbol,symbol_id,pair,t,d,pt,pdta,costs,validation,balanced=balanced)
        if frame is None:
            continue
        for mode in (0,1):
            result = outcomes(symbol,t,d,frame,width,costs,mode)
            for col in ('net_r','net_bps','reason','held','tie'):
                values = result[col]
                frame[col+str(mode)] = values.astype('float32') if col.startswith('net') else values
        frame['deadline'] = np.minimum(frame.minute+HOLD[width],frame.minute//1440*1440+CUTOFF)
        chunks.append(frame)
    if not chunks:
        raise ValueError('No opportunities for '+symbol)
    all_rows = pd.concat(chunks,ignore_index=True)
    path = directory/(symbol+'.parquet')
    all_rows.to_parquet(path,compression='zstd',index=False)
    return dict(rows=len(all_rows),sha256=digest(path),pairs=all_rows.pair.value_counts().to_dict())


def prepare(root,index,symbols,directory,validation,costs,notify,*,balanced=False):
    directory.mkdir(parents=True,exist_ok=True)
    files = {}
    for i,symbol in enumerate(symbols):
        notify(stage='Simulating '+symbol,percent=round(50*i/len(symbols)))
        files[symbol] = generate(root,index,symbol,i,(validation-EPOCH).days*1440,costs,directory,balanced=balanced)
        notify(rows=sum(f['rows'] for f in files.values()),percent=round(50*(i+1)/len(symbols)))
    save(directory/'dataset.json',dict(files=files,symbols=list(symbols),costs=asdict(costs),
                                       balanced=balanced,validation=str(validation),sampling=SAMPLING))
    return files


if __name__=='__main__':
    index = json.loads((ROOT/'index.json').read_bytes())
    ft.check_index(index)
    _,test = split_times(index['end'])
    validation=test-timedelta(days=455)
    folder = ROOT/'training'/'policy-v5-preflight'
    save(folder/'source.json',index)
    for group,symbols in GROUPS.items():
        print(prepare(ROOT,index,symbols,folder/group,validation,Costs(),lambda **kw:print(kw,flush=True),
                      balanced=True),flush=True)
