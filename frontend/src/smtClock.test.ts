import {expect,it} from 'vitest';
import {smtInstant,smtTime} from './smtClock';

it('displays an unverified broker label without a UTC suffix',()=>{
  const event={provenance:{authority:'VERIFIED_MT5_CAPTURE'}};
  expect(smtInstant(event,3600)).toBeNull();
  expect(smtTime(event,3600)).toBe('1970-01-01T01:00:00.000 broker time (UTC unverified)');
  expect(smtInstant(event,3600,'SMT_SOURCE_CORRECTED')).toBe(3600);
});
