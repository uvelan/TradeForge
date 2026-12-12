import type {Candle} from './types';

export function reviewCutoffs(lanes:{bars:Candle[]}[],decision:number|null):number[]{
  const values=lanes.flatMap(lane=>lane.bars.flatMap(bar=>
    bar.available_at!==undefined&&Number.isFinite(bar.available_at)&&(decision==null||bar.available_at<=decision)
      ?[bar.available_at]:[]));
  if(decision!=null)values.push(decision);
  return [...new Set(values)].sort((a,b)=>a-b);
}
