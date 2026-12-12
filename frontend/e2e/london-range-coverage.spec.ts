import {openInspector} from './inspector';
import {expect,test} from '@playwright/test';

test.use({timezoneId:'America/New_York'});
for(const {season,month,utcHour} of [
  {season:'GMT',month:'01',utcHour:'10'},
  {season:'BST',month:'07',utcHour:'09'},
]){
  test('London date report shows paired gap opens without changing the verdict ('+season+')',async({page})=>{
    const dates=[13,14,15].map(day=>`2026-${month}-${day}`);
    const start=(date:string)=>Date.parse(`${date}T${utcHour}:00:00Z`)/1000;
    const id='london-range-coverage';
    const cutoff=start(dates[2])+16*60;
    const market={symbol:'EURUSD',timeframe:'M1',source:'DUKASCOPY_SAVED',synthetic:false,feed_id:'fixture',
      price_basis:'BID',partitions:[{id:'frozen-m1',sha256:'f'.repeat(64)}],replay_cutoffs:[cutoff],
      coverage:{start:cutoff-120,end:cutoff,gaps:[],duplicate_bars:0,truncated:false},
      candles:[{time:cutoff-60,available_at:cutoff,open:1.1,high:1.11,low:1.09,close:1.1}],
    };
    await page.addInitScript(()=>{
      for(const [key,value] of Object.entries({page:'terminal',source:'DUKASCOPY_SAVED',timeframe:'M1','chart-views':'1'}))
        localStorage.setItem('tradeforge.workspace.'+key,value);
    });
    await page.route('**/research/api/**',route=>{
      const {pathname,searchParams}=new URL(route.request().url());
      if(pathname.endsWith('/london-setup'))return route.fulfill({json:{cutoff,candidates:[],execution:'UNAVAILABLE: no executable quote was evaluated',
        primary_pins:market.partitions,peer_pins:[]}});
      if(pathname.endsWith('/london-range')){
        expect(Object.fromEntries(searchParams)).toEqual({first:dates[0],last:dates[2],cutoff:String(cutoff),require_sweep:'false'});
        return route.fulfill({json:{report_id:'coverage-control',days:[
          {date:dates[0],state:'NO_SETUP',candidates:[],missing:{EURUSD:[],GBPUSD:[]}},
          {date:dates[1],state:'NO_SETUP',candidates:[],missing:{EURUSD:[start(dates[1])+14*60],GBPUSD:[start(dates[1])+14*60]}},
          {date:dates[2],state:'UNAVAILABLE',candidates:[],missing:{EURUSD:[start(dates[2])+13*60,start(dates[2])+14*60],GBPUSD:[start(dates[2])+14*60]}},
        ]}});
      }
      if(pathname.endsWith('/market/candles'))return route.fulfill({json:market});
      if(pathname.endsWith('/replay/sessions'))return route.fulfill({json:[{id,position:0,updated_at:new Date(cutoff*1000).toISOString()}]});
      if(pathname.endsWith('/replay/sessions/'+id))return route.fulfill({json:{id,market,views:{},checkpoint:{position:0,bookmarks:[]},
        request:{start:cutoff-120,end:cutoff,window_bars:5000}}});
      if(pathname.endsWith('/drawings'))return route.fulfill({json:{schema_version:1,revision:0,items:[]}});
      if(pathname.endsWith('/indicators/signals'))return route.fulfill({json:{items:[]}});
      return route.fulfill({json:[]});
    });

    await page.goto('/');
    await page.getByLabel('Resume saved replay').selectOption(id);
    await openInspector(page, 'Provenance');
    await page.getByText('London CISD v1 · EURUSD',{exact:true}).click();
    await page.getByText('Backtest London dates on this frozen archive',{exact:true}).click();
    await page.getByLabel('First London date').fill(dates[0]);
    await page.getByRole('button',{name:'Evaluate closed windows'}).click();
    const [complete,lateGap,decisionGap]=dates.map(name=>page.getByRole('region',{name}));
    await expect(complete).toContainText(`${dates[0]} · NO_SETUP · 0 eligible`);
    await expect(complete).toContainText('No missing M1 candle opens reported.');
    await expect(lateGap).toContainText(`${dates[1]} · NO_SETUP · 0 eligible`);
    await expect(lateGap.getByRole('listitem')).toHaveText(['EURUSD: 10:14','GBPUSD: 10:14']);
    await expect(decisionGap).toContainText(`${dates[2]} · UNAVAILABLE · 0 eligible`);
    await expect(decisionGap.getByRole('listitem')).toHaveText(['EURUSD: 10:13, 10:14','GBPUSD: 10:14']);
  });
}
