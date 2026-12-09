import {expect, it, vi} from 'vitest';
import type {IChartApi, ISeriesApi} from 'lightweight-charts';
import {FvgLayer} from './FvgLayer';

it('keeps order block right edges on their own candles as more bars appear', () => {
  const chart = {timeScale: () => ({timeToCoordinate: (time:number) => time})};
  const series = {priceToCoordinate: (price:number) => 100 - price};
  const layer = new FvgLayer(chart as unknown as IChartApi, series as unknown as ISeriesApi<'Candlestick'>);
  const fillRect = vi.fn<(x:number, y:number, width:number, height:number) => void>();
  const fillText=vi.fn();
  const frame = {context:{fillRect,fillText,save:vi.fn(),restore:vi.fn(),strokeText:vi.fn(),measureText:()=>({width:50})}, mediaSize:{width:600,height:180}};
  const target = {useMediaCoordinateSpace: (draw:(scope:typeof frame) => void) => draw(frame)};
  const zone = {kind:'ob' as const, label:'Bearish OB', direction:'BEARISH' as const, c_time:100, remaining_lower:20, remaining_upper:30};

  function rightEdges(times:number[], activeEnd:number) {
    fillRect.mockClear();
    fillText.mockClear();
    layer.update([{...zone,id:'finished',endTime:200},{...zone,id:'active',endTime:activeEnd}],times);
    const renderer = layer.paneViews()[0].renderer()!;
    renderer.draw(target as unknown as Parameters<typeof renderer.draw>[0]);
    expect(fillText.mock.calls.map(([label])=>label)).toEqual(fillRect.mock.calls.map(()=>zone.label));
    return fillRect.mock.calls.map(([x,,width]) => x + width);
  }

  expect(rightEdges([100,200,300,400],300)).toEqual([200,300]);
  expect(layer.zoneAt(170,75)).toBe('active');
  expect(layer.zoneAt(280,62)).toBe('active');
  expect(layer.zoneAt(320,75)).toBeUndefined();
  expect(rightEdges([100,200,300,400,500],400)).toEqual([200,400]);
  expect(rightEdges([300,400,500],400)).toEqual([400]);
});
