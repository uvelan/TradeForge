export const emptyFilters={q:'',instrument:'',direction:'',timeframe:'',source:'',status:'',start:'',end:''};
export type ScanFilters=typeof emptyFilters;
export const columnViews={
  Setup:['Pair','Direction','State','Confirmed at','Latest transition'],
  Market:['Pair','Timeframe','Direction','State','Latest transition'],
  Data:['Pair','Timeframe','Source','Confirmed at','Latest transition'],
} as const;
export type ColumnView=keyof typeof columnViews;
export type Scan={filters:ScanFilters;sort:'newest'|'oldest';view:ColumnView};
const storage='tradeforge.workspace.smt-scans.v1';
export function readScan(params:URLSearchParams):Scan{
  const filters={...emptyFilters};
  for(const key of Object.keys(filters) as (keyof ScanFilters)[])filters[key]=params.get('scan.'+key)||'';
  const view=params.get('scan.view');
  return {filters,sort:params.get('scan.sort')==='oldest'?'oldest':'newest',view:view&&Object.hasOwn(columnViews,view)?view as ColumnView:'Setup'};
}
export function scanParams(scan:Scan){
  const p=new URLSearchParams();
  for(const [key,value] of Object.entries(scan.filters))if(value.trim())p.set('scan.'+key,value.trim());
  p.set('scan.sort',scan.sort);p.set('scan.view',scan.view);return p;
}
export function savedScans():{name:string;scan:Scan}[]{
  try{
    const records=JSON.parse(localStorage.getItem(storage)??'[]');
    return records.filter((r:{name?:string;query?:string})=>typeof r?.name==='string'&&typeof r.query==='string')
      .map((r:{name:string;query:string})=>({name:r.name,scan:readScan(new URLSearchParams(r.query))}));
  }catch{return [];}
}
export function saveScan(name:string,scan:Scan){
  const next=savedScans().filter(s=>s.name!==name).concat({name,scan});
  localStorage.setItem(storage,JSON.stringify(next.map(s=>({name:s.name,query:scanParams(s.scan).toString()}))));
  return next;
}
