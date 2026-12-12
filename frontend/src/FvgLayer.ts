import type {IChartApi, ISeriesApi, ISeriesPrimitive, UTCTimestamp} from 'lightweight-charts';
type PriceZone = {id:string;label:string;c_time:number;endTime?:number;remaining_lower:number;remaining_upper:number;
  direction:'BULLISH'|'BEARISH'; kind?:'ob'|'crt'; midpoint?:number; fill?:boolean};

export class FvgLayer implements ISeriesPrimitive {
  private zones: PriceZone[] = [];
  private times: number[] = [];
  private hitAreas: {id:string;left:number;right:number;top:number;bottom:number}[] = [];

  zoneAt(x:number,y:number) {
    // Later zones and their captions are painted over earlier ones.
    for(let i=this.hitAreas.length-1;i>=0;i--){
      const area=this.hitAreas[i];
      if(x>=area.left&&x<=area.right&&y>=area.top&&y<=area.bottom)return area.id;
    }
  }

  private repaint?: () => void;

  constructor(private chart: IChartApi, private series: ISeriesApi<'Candlestick'>) {}

  attached({requestUpdate}: {requestUpdate: () => void}) {
    this.repaint = requestUpdate;
  }

  detached() {
    this.repaint = undefined;
  }

  update(zones: PriceZone[], times: number[]) {
    this.hitAreas = [];
    this.zones = zones;
    this.times = times;
    this.repaint?.();
  }

  paneViews(): ReturnType<NonNullable<ISeriesPrimitive['paneViews']>> {
    return [{
      zOrder: () => 'bottom',
      renderer: () => ({
        draw: target => target.useMediaCoordinateSpace(({context, mediaSize}) => {
          this.hitAreas = [];
          const last = this.times.at(-1);
          if (last === undefined) return;
          const scale = this.chart.timeScale();
          for (const zone of this.zones) {
            const start = this.times.find(time => time >= zone.c_time);
            const endTime = Math.min(zone.endTime ?? last, last);
            if (start === undefined || endTime < start) continue;
            const end = scale.timeToCoordinate(endTime as UTCTimestamp);
            if (end === null) continue;
            const x = scale.timeToCoordinate(start as UTCTimestamp);
            const top = this.series.priceToCoordinate(zone.remaining_upper);
            const bottom = this.series.priceToCoordinate(zone.remaining_lower);
            if (x === null || top === null || bottom === null) continue;
            const left = Math.max(0, x - 3);
            const right = Math.min(mediaSize.width, zone.endTime === undefined ? end + 6 : end);
            if (right <= left) continue;
            context.fillStyle = zone.kind === 'crt' ? 'rgba(250,204,21,0.16)' : zone.kind === 'ob'
              ? (zone.direction === 'BULLISH' ? 'rgba(96,165,250,0.25)' : 'rgba(251,146,60,0.25)')
              : (zone.direction === 'BULLISH' ? 'rgba(45,212,191,0.23)' : 'rgba(244,114,182,0.23)');
            if(zone.fill!==false){
              const height=Math.max(1,bottom-top);
              context.fillRect(left,top,right-left,height);
              this.hitAreas.push({id:zone.id,left,right,top,bottom:top+height});
            }
            if(zone.kind==='crt'){
              context.save();
              context.strokeStyle='#c9a84a';
              context.lineWidth=1;
              context.beginPath();
              if(zone.fill!==false){
                context.moveTo(left,top);context.lineTo(right,top);
                context.moveTo(left,bottom);context.lineTo(right,bottom);
              }
              if(zone.midpoint!==undefined){
                const middle=this.series.priceToCoordinate(zone.midpoint);
                if(middle!==null){
                  context.moveTo(left,middle);context.lineTo(right,middle);
                  this.hitAreas.push({id:zone.id,left,right,top:middle-3,bottom:middle+3});
                }
              }
              context.stroke();
              context.restore();
            }
            const labelY=zone.fill===false&&zone.midpoint!==undefined?this.series.priceToCoordinate(zone.midpoint):top;
            if(labelY===null||bottom<0||labelY>mediaSize.height)continue;
            context.save();
            context.font='600 11px system-ui, sans-serif';
            context.textBaseline='middle';
            const width=context.measureText(zone.label).width;
            const labelX=Math.max(3,Math.min(right-width-4,mediaSize.width-width-3));
            const y=Math.max(8,Math.min(labelY+(bottom-labelY>=18?9:-8),mediaSize.height-8));
            context.lineWidth=3;
            context.strokeStyle='#0a1119';
            context.strokeText(zone.label,labelX,y);
            context.fillStyle='#eef3f8';
            context.fillText(zone.label,labelX,y);
            this.hitAreas.push({id:zone.id,left:labelX,right:labelX+width,top:y-7,bottom:y+7});
            context.restore();
          }
        }),
      }),
    }];
  }
}
