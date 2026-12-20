"""Independent historical tests using two untouched evaluation windows."""
import json
from datetime import date
from shutil import copyfile

import pyarrow as pa
import pyarrow.parquet as pq

from scripts.ai_history import ROOT, SYMBOLS, digest, save
from scripts.ai_history_check import HISTORY, capture, main as archive
from scripts.ai_features import check_index
from scripts.ai_train import train, EPOCH, GROUPS
from scripts.ai_replication import compare, read
from scripts.ai_execution import Costs
from scripts.ai_policy_data import prepare

GAP=ROOT/'replications'/'to-20211219'
EARLY=ROOT/'replications'/'201601-201812'


def gap_index():
    source=read(HISTORY/'index.json')
    if source['end']!='2021-10-31' or source['errors']:
        raise ValueError('Incompatible history')
    files=list(source['done'])
    for row in files:
        relative='minutes/'+row['symbol']+'/'+row['month']+'.parquet'
        if not (GAP/relative).is_file():
            (GAP/relative).parent.mkdir(parents=True,exist_ok=True)
            copyfile(HISTORY/relative,GAP/relative)
        if digest(GAP/relative)!=row['sha256']:
            raise ValueError('Copied month differs')
    for symbol in SYMBOLS:
        for month in ('2021-11','2021-12'):
            path=GAP/'minutes'/symbol/(month+'.parquet')
            result=capture((symbol,date.fromisoformat(month+'-01')),GAP)
            if 'error' in result:
                raise ValueError(result['error'])
            record=read(path.with_suffix('.json'))
            if record['sha256']!=digest(path):
                raise ValueError('Bad monthly digest')
            if month=='2021-12' and record['end']!='2021-12-19':
                table=pq.read_table(pa.BufferReader(path.read_bytes()))
                times=table['time'].cast(pa.int64()).to_numpy()
                stop=(date(2021,12,20)-EPOCH).days*86400000
                table=table.slice(0,int(times.searchsorted(stop)))
                tmp=path.with_suffix('.writing')
                pq.write_table(table,tmp,compression='zstd')
                tmp.replace(path)
                record.update(end='2021-12-19',bars=table.num_rows,
                              ticks=int(table['ticks'].to_numpy().sum()),sha256=digest(path))
                record.pop('last',None)
                save(path.with_suffix('.json'),record)
            files.append(record)
    index=dict(source,end='2021-12-19',done=files,total=len(files))
    check_index(index,replication=True)
    save(GAP/'index.json',index)


def window(root):
    if root==GAP:
        return date(2021,5,2),date(2021,11,1)
    if root==EARLY:
        return date(2017,7,2),date(2018,1,1)
    raise ValueError('Unknown research window')


def prepare_check(root):
    validation,test=window(root)
    index=read(root/'index.json')
    check_index(index,replication=True)
    if ((root==EARLY and index['end']!='2018-12-31') or
            (root==GAP and index['end']!='2021-12-19')):
        raise ValueError('Wrong evaluation period')
    target=root/'examples'
    save(target/'source.json',index)
    for group,symbols in GROUPS.items():
        prepare(root,index,symbols,target/group,validation,Costs(),lambda **v:print(group,v,flush=True))


def evaluate(root):
    validation,test=window(root)
    runs=[]
    for engine in ('strategy-v3','strategy-v4'):
        state=train(root, replication=True, target_r=2, prepared=root/'examples',
                    version=engine, period=(validation,test))
        if any(row['stage'] not in ('Complete','Insufficient data') for row in state['models']):
            raise RuntimeError('Incomplete '+engine)
        runs.append(state)
    compare(root,*runs)


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('window',choices=['2018','gap'])
    args=parser.parse_args()
    if args.window=='2018':
        root=EARLY
        if archive(root,date(2016,1,1),date(2018,12,31)):
            raise SystemExit('Incomplete historical archive')
    else:
        root=GAP
        gap_index()
    prepare_check(root)
    evaluate(root)
