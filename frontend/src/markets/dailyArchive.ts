import {useState} from 'react';
import {api} from '../api';
import {useData} from '../useResearchData';
import {root,type Venue} from './model';

export const base=root+'/daily';
export type Scope={venue:Venue;symbol:string};
export type Saved={id:string;name:string;revision:number;kind:string;created:string;summary?:string;cursor:number};
export type RecordOf<T>=Saved & {data:T};
export function itemPath(scope:Scope,kind:string,key:string){
  return base+'/item/'+key+'?'+new URLSearchParams({venue:scope.venue,symbol:scope.symbol,kind});
}
export function useArchive(scope:Scope){
  const [rev,bump]=useState(0);
  const [older,append]=useState<Saved[]>([]);
  const [done,finish]=useState(false);
  const path=base+'/catalog?'+new URLSearchParams({venue:scope.venue,symbol:scope.symbol});
  const result=useData<Saved[]>(path,rev);
  const items=[...(result?.data??[]),...older];
  const last=items.at(-1);
  async function more(){
    if(last){
      const page=await api.get<Saved[]>(path+'&before='+last.cursor);
      append([...older,...page]);finish(page.length<100);
    }
  }
  return {items,more:!done&&items.length&&items.length%100===0?more:undefined,error:result?.error,
    refresh:()=>{finish(false);append([]);bump(n=>n+1);}};
}
