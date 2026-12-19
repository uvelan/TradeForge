import {PriceView} from './PriceView';
import {useEffect, useRef, useState} from 'react';
import {ArrowRight, ChartCandlestick, Check, Minus, Plus} from 'lucide-react';
import {clock, planMetrics, price, replayHref, studies, type Study} from './midnightStudies';
import {aussieBars, shortAussieBars, sterlingBars} from './midnightStudyBars';
import './midnightStudy.css';

const layers = ['Sessions', 'FVG', 'Structure', 'Trade plan'] as const;
const blue = '#2454df';
const ink = '#1f2937';
const up = '#089981';
const down = '#f23645';
const labelStyle = {paintOrder:'stroke',stroke:'#ffffffde',strokeWidth:3,strokeLinejoin:'round'} as const;

function PriceChart({study, visible, zoom}: {
  study: Study; visible: boolean[]; zoom: number;
}) {
  const host = useRef<HTMLDivElement>(null);
  const [size,setSize] = useState({w:1200,h:600});
  const [cursor,setCursor] = useState<number>();
  const [sessions,gaps,structure,plan] = visible;
  const sterling = study.pair==='GBPUSD';
  const long = study.id==='aud-long';
  const bars = sterling ? sterlingBars : long ? aussieBars : shortAussieBars;
  const {bounds:[first,last,top,bottom],levels:[entry,stop,target],asia,london,midnight} = study;
  const [from,to,pivot,structureLabel] = study.structure;
  const lastBar = bars[bars.length-1];
  const [minute,o,h,l,c] = bars[cursor??bars.length-1];
  const [start,end] = study.plan;
  const width = Math.max(970,size.w)*zoom;
  const axis = width-102;
  const height = size.h;
  const floor = height-34;
  const x = (m:number) => (m-first)/(last-first)*axis;
  const y = (p:number) => (top-p)/(top-bottom)*floor;
  const barWidth = (x(3)-x(0))*.76;
  const font = Math.max(16,Math.min(27,axis/62,height/28));
  const closeColor = lastBar[4]>=lastBar[1]?'#007969':'#cc2239';
  const clipped = h>=top || l<=bottom;
  const tags: [number,string,string][] = [[lastBar[4],study.pair,closeColor]];
  if(plan)tags.push([entry,'Entry','#526174'],[stop,'Stop','#c82a40'],[target,'Target','#007969']);
  const ticks: number[] = [];
  for(let p=Math.ceil(bottom/study.tick)*study.tick;p<=top;p+=study.tick){
    if(y(p)>12 && y(p)<floor-10 && tags.every(([v])=>Math.abs(y(v)-y(p))>21))ticks.push(p);
  }
  const times: number[] = [];
  for(let m=Math.ceil(first/15)*15;m<=last;m+=15)if(x(m)>18)times.push(m);

  useEffect(()=>{
    const element = host.current!;
    const observer = new ResizeObserver(([{contentRect}])=>{
      setSize({w:contentRect.width,h:contentRect.height});
    });
    observer.observe(element);
    return ()=>observer.disconnect();
  },[]);
  useEffect(()=>{
    const element = host.current!;
    element.scrollLeft = x(start) - element.clientWidth*.54;
  },[width,study]);

  function box(m:number,n:number,a:number,b:number,fill:string,stroke='none') {
    return <rect x={x(m)} y={y(Math.max(a,b))} width={x(n)-x(m)} height={Math.abs(y(a)-y(b))}
      fill={fill} stroke={stroke} strokeWidth={1.6}/>;
  }
  function horizontal(m:number,n:number,p:number,color:string,dash?:string,weight=1) {
    return <line x1={x(m)} x2={x(n)} y1={y(p)} y2={y(p)} stroke={color} strokeWidth={weight} strokeDasharray={dash}/>;
  }
  const inspect = (pos:number)=>setCursor(Math.max(0,Math.min(bars.length-1,pos)));
  return <PriceView label={study.label} scope={"midnight."+study.id} digits={5} bars={bars.map(([minute,open,high,low,close])=>({time:minute,open,high,low,close}))} format={m=>String(Math.floor(m/60)).padStart(2,"0")+":"+String(m%60).padStart(2,"0")}>
    <div className="study-tape" aria-live="polite">
      <strong>{study.pair} · 3m · {study.broker}</strong>
      <span>{clock(minute)} NY{clipped?' · clipped':''}</span>
      <span className={o>c?'fall':'rise'}>O {price(o)}　H {price(h)}　L {price(l)}　C {price(c)}</span>
      <span className="study-quote">At {clock(study.captured)} · {study.bid?'Bid '+price(study.bid)+' · ':''}Ask {price(study.ask)}</span>
    </div>
    <div className="study-plot" ref={host} tabIndex={0} role="region" aria-label="Inspect 3-minute candles with the left and right arrow keys"
      onKeyDown={event=>{
        if(event.key==='Escape')setCursor(undefined);
        if(event.key==='ArrowLeft'||event.key==='ArrowRight'){
          event.preventDefault();
          const next=(cursor??bars.length-1)+(event.key==='ArrowLeft'?-1:1);
          inspect(next);
          const edge=x(bars[next]?.[0]??minute)-event.currentTarget.scrollLeft;
          if(edge<24||edge>size.w-24)event.currentTarget.scrollLeft+=edge-size.w/2;
        }
      }}>
      <svg width={width} height={height} role="img" aria-label={study.label+' · Midnight model on 12 June 2026'}
        onPointerLeave={()=>setCursor(undefined)} onPointerMove={e=>{
          const px=e.clientX-e.currentTarget.getBoundingClientRect().left;
          if(px>x(lastBar[0])+barWidth)setCursor(undefined);
          else inspect(Math.round((px-x(bars[0][0]))/(x(3)-x(0))));
        }}>
        <defs><clipPath id="study-area"><rect width={axis} height={floor}/></clipPath></defs>
        <g clipPath="url(#study-area)">
          {sessions&&<g data-layer="sessions">
            {box(first,57,asia[0],asia[1],'#fde8ef')}
            {horizontal(first,asia[2],asia[0],'#e91e63')}
            {horizontal(first,asia[3],asia[1],'#e91e63')}
            {box(180,lastBar[0],london[0],london[1],'#e5f8fb')}
            {horizontal(180,lastBar[0],london[0],'#00a8c1')}
            {horizontal(180,lastBar[0],london[1],'#00a8c1')}
            {sterling&&<line x1={x(0)} x2={x(0)} y2={floor} stroke="#50abbe"/>}
          </g>}
          {gaps&&study.gaps.map(([m,n,hi,lo],i)=>
            <g key={m} data-layer="gap">
              {i===2&&long?box(m,n,hi,lo,'#46a76040'):box(m,n,hi,lo,'#476a6650','#9c27b0')}
              <title>{i?'3':'15'} min FVG · {price(lo)} – {price(hi)}</title>
            </g>)}
          {plan&&<g data-layer="plan">
            {box(start,end,entry,stop,'#f2364533')}
            {box(start,end,entry,target,'#0899815b')}
            {horizontal(start,end,entry,'#68737b')}
            {horizontal(start,end,stop,'#f2364580')}
            {horizontal(start,end,target,'#08998180')}
            <line x1={x(start)} y1={y(entry)} x2={x(end)} y2={y(target)} stroke="#74808c" strokeDasharray="5 5"/>
          </g>}
          {sessions&&horizontal(Math.max(first,0),last,midnight,'#398ea2','5 5')}
          {structure&&horizontal(from,to,pivot,blue,undefined,2)}
          <g shapeRendering="crispEdges">
            {bars.map(([t,open,high,low,close])=>{
              const color=open<=close?up:down;
              return <g key={t} fill={color}>
                <line x1={x(t)} y1={y(high)} x2={x(t)} y2={y(low)} stroke={color}/>
                <rect x={x(t)-barWidth/2} width={barWidth} y={y(Math.max(open,close))} height={Math.max(1,Math.abs(y(open)-y(close)))}/>
              </g>;
            })}
          </g>
          {horizontal(first,last,lastBar[4],closeColor,'1 3')}
        </g>
        {sessions&&<g fontSize="12" fill="#076579" style={labelStyle}>
          <text x={axis-32} y={y(midnight)-6} textAnchor="end">Midnight</text>
          <text x={x((180+lastBar[0])/2)} y={Math.max(15,y(london[0])-9)} textAnchor="middle">London</text>
          <text x="10" y={Math.max(16,y(asia[0])+16)} fill="#a2194c">Asia</text>
        </g>}
        <g fill={blue} fontSize={font} fontWeight="500" style={labelStyle}>
          {gaps&&<>
            <text x={x(sterling?94:long?182:159)} y={y(study.gaps[0][2])-(sterling?font*1.7:10)}>15 min FVG</text>
            <text x={x(study.gaps[1][1])+13} y={y((study.gaps[1][2]+study.gaps[1][3])/2)+font*.35}>3 min FVG</text>
          </>}
          {structure&&<text data-layer="structure" x={x(study.id==='aud-short'?125:from)-4} y={y(pivot)+(sterling?font*1.55:-font*.95)}
            textAnchor={sterling?'end':'start'}>{structureLabel}</text>}
          {plan&&study.id!=='aud-short'&&<text x={x(sterling?231:133)} y={sterling?y(134106):y(70455)+font}>
            {sterling?'3 min Midnight Model':'3M AUDUSD'}
            <tspan x={x(sterling?231:133)} dy="1.12em">{sterling?'SELL':'Midnight Model'}</tspan>
            <tspan x={x(sterling?231:133)} dy="1.12em">{sterling?'FVG Entry':'FVG BUY'}</tspan>
          </text>}
        </g>
        <g fill={ink} fontSize="12" className="study-axis">
          <path d={'M0 '+floor+' H'+axis+' V0'} fill="none" stroke="#e1e5eb"/>
          {times.map(m=><text key={m} x={x(m)} y={floor+22} textAnchor="middle" fontWeight={m%60?'400':'700'}>{clock(m)}</text>)}
          {ticks.map(p=><text key={p} x={width-9} y={y(p)+4} textAnchor="end">{price(p)}</text>)}
          {tags.map(([p,label,color])=><g key={p} transform={'translate('+width+','+Math.min(floor-11,y(p))+')'}>
            <rect x={-121} y={-10} width={121} height={20} fill={color}/>
            <text x={-7} y={4} textAnchor="end" fill="white" fontWeight="600">{label} {price(p)}</text>
          </g>)}
          {cursor!==undefined&&<g pointerEvents="none">
            {horizontal(first,last,c,ink,'3 4')}
            <line x1={x(minute)} x2={x(minute)} y2={floor} stroke={ink} strokeDasharray="3 4"/>
            <circle cx={x(minute)} cy={y(c)} r="4" stroke="white" fill={ink}/>
            <rect x={Math.max(0,x(minute)-28)} y={floor} width={56} height="30" fill={ink}/>
            <text x={Math.max(28,x(minute))} y={floor+21} fill="white" textAnchor="middle">{clock(minute)}</text>
          </g>}
        </g>
      </svg>
    </div>
  </PriceView>;
}

export default function MidnightStudy() {
  const initial = new URLSearchParams(location.search).get('midnight-study');
  const [study,select] = useState(studies.find(s=>s.id===initial)??studies[0]);
  const [visible,setVisible] = useState(layers.map(()=>true));
  const [zoom,setZoom] = useState(1);
  const {side,risk,reward,multiple} = planMetrics(study);
  function choose(next: Study) {
    select(next);
    history.replaceState(null,'','/?midnight-study='+next.id);
  }
  return <div className="midnight-study">
    <header>
      <h1><ChartCandlestick size={21} aria-hidden/> Midnight model</h1>
      <nav aria-label="June 12 examples">
        {studies.map((s,i)=><button key={s.id} onClick={()=>choose(s)} aria-pressed={study===s}>
          <span>0{i+1}</span> {s.pair} {planMetrics(s).side}
        </button>)}
      </nav>
      <a href={replayHref(study)}>Compare in replay <ArrowRight size={16} aria-hidden/></a>
    </header>
    <div className="study-tools">
      <strong>12 Jun 2026 · New York</strong>
      <div role="group" aria-label="Chart layers">
        {layers.map((label,i)=><button key={label} aria-pressed={visible[i]}
          onClick={()=>setVisible(visible.map((v,j)=>j===i?!v:v))}>
          <span>{visible[i]&&<Check size={12} strokeWidth={3}/>}</span>{label}
        </button>)}
      </div>
      <div role="group" aria-label="Horizontal zoom">
        <button aria-label="Zoom out" disabled={zoom<=1} onClick={()=>setZoom(zoom-.25)}><Minus size={16}/></button>
        <button aria-label="Reset zoom" onClick={()=>setZoom(1)}>{zoom*100}%</button>
        <button aria-label="Zoom in" disabled={zoom>=3} onClick={()=>setZoom(zoom+.25)}><Plus size={16}/></button>
      </div>
    </div>
    <PriceChart key={study.id} study={study} visible={visible} zoom={zoom}/>
    <footer>
      <strong>{side} · ≈{clock(study.plan[0])} NY</strong>
      {study.levels.map((p,i)=><span key={p}>{['Entry','Stop','Target'][i]} <b>{price(p)}</b></span>)}
      <span>Risk <b>{risk} pips</b></span>
      <span>Reward <b>{reward} pips</b></span>
      <span>Planned <b>{multiple}R</b></span>
      <small>Manual study · Candles, times and zones estimated from the image. No simulated fills.</small>
    </footer>
  </div>;
}
