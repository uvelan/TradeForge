import './chartPanes.css';

export const paneCounts=['1','2','3','4'] as const;
export type PaneCount=typeof paneCounts[number];
export type PaneLayout={viewCount:PaneCount;setViewCount:(value:PaneCount)=>void};

export function ChartPanes({count,onChange,locked=false}:{
  count:number;onChange:(value:PaneCount)=>void;locked?:boolean;
}){
  return <div className="chart-panes" role="group" aria-label="Chart panes">
    <span>Panes</span>
    {paneCounts.map(value=>{
      const label=value==='1'?'1 pane':value+' panes';
      return <button key={value} type="button" aria-label={label} aria-pressed={count===Number(value)}
        disabled={locked} title={locked?'Exit archive replay to change the layout':label}
        onClick={()=>onChange(value)}>
        <svg width="17" height="16" viewBox="0 0 18 16" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
          <rect x="1" y="1" width="16" height="14" rx="2"/>
          {value==='2'&&<path d="M9 1v14"/>}
          {value==='3'&&<path d="M1 8h16M9 8v7"/>}
          {value==='4'&&<path d="M1 8h16M9 1v14"/>}
        </svg>{value}
      </button>;
    })}
  </div>;
}
