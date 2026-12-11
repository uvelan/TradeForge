import {expect,it} from 'vitest';
import {reviewCutoffs} from './reviewPlayback';
import {replayAvailability} from './replayClock';
import {visibleAt} from './ReplayControls';
const bar=(time:number,available_at:number)=>({time,available_at,open:1,high:1,low:1,close:1});
it('replays a late ninth candle after the tenth without reordering the plotted axis',()=>{
 const primary=[bar(1,21),bar(2,22),bar(3,31),bar(4,30)];
 const peer=[bar(1,28),bar(2,30),bar(3,31)];
 expect(reviewCutoffs([{bars:primary},{bars:peer}],31)).toEqual([21,22,28,30,31]);
 expect(visibleAt(primary,30,0).map(b=>b.time)).toEqual([1,2,4]);
 expect(visibleAt(primary,31,0).map(b=>b.time)).toEqual([1,2,3,4]);
});
it('groups equal arrivals and retains a later decision boundary',()=>{
 expect(reviewCutoffs([{bars:[bar(1,30),bar(2,30),bar(3,31)]}],32)).toEqual([30,31,32]);
 expect(reviewCutoffs([{bars:[bar(1,30),bar(2,31)]}],30)).toEqual([30]);
});
it('uses verified quick availability and preserves a missing-receipt fallback',()=>{
 const native={...bar(120,240),session_utc_open:60,session_utc_available_at:180};
 expect(replayAvailability(native,60,true)).toBe(180);
 expect(replayAvailability({...native,session_utc_available_at:null},60,true)).toBeNull();
 const {available_at,session_utc_available_at,...missing}=native;
 expect(replayAvailability(missing,60,true)).toBe(120);
 expect(replayAvailability(bar(120,240),60,true)).toBeNull();
});
