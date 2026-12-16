export function Trace({values,label}:{values:number[];label:string}){
  const low=Math.min(...values),high=Math.max(...values);
  const points=values.map((v,i)=>[i*680/Math.max(1,values.length-1),high===low?70:130-120*(v-low)/(high-low)].join(',')).join(' ');
  return <figure className="tf-trace">
    <svg viewBox="0 0 680 140" preserveAspectRatio="none" role="img" aria-label={label}>
      {[10,50,90,130].map(y=><path key={y} d={'M0 '+y+'h680'} stroke="currentColor" opacity=".15"/>)}
      <polygon points={'0,140 '+points+' 680,140'} fill="currentColor" opacity=".09"/>
      <polyline points={points} fill="none" stroke="currentColor" strokeWidth="2" vectorEffect="non-scaling-stroke"/>
    </svg>
    <figcaption>{label} · Low {low.toFixed(4)} · High {high.toFixed(4)}</figcaption>
  </figure>;
}
