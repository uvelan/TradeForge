import {describe,expect,it} from 'vitest';
import {activeKillZones,classifyKillZone,marketSessions,sessionBounds} from './marketSessions';

const utc=(stamp:string)=>Date.parse(stamp)/1000;
const hours={asia:marketSessions[0].kill,london:marketSessions[1].kill,'new-york':marketSessions[2].kill};
const idAt=(stamp:string)=>activeKillZones(utc(stamp),hours)[0]?.session.id;

describe('configured market kill zones',()=>{
  it.each([
    ['2026-07-06T06:59:59Z',undefined],
    ['2026-07-06T07:00:00Z','london'],
    ['2026-07-06T07:30:00Z','london'],
    ['2026-07-06T09:00:00Z',undefined],
    ['2026-01-05T07:30:00Z',undefined],
    ['2026-01-05T08:00:00Z','london'],
    ['2026-03-20T07:30:00Z',undefined],
    ['2026-03-20T12:30:00Z','new-york'],
    ['2026-03-30T07:30:00Z','london'],
    ['2026-01-05T12:30:00Z',undefined],
    ['2026-01-05T13:00:00Z','new-york'],
    ['2026-07-04T07:30:00Z',undefined],
    ['2026-07-05T12:30:00Z',undefined],
  ])('resolves local boundaries and market weekdays at %s',(stamp,id)=>{
    expect(idAt(stamp)).toBe(id);
  });

  it('uses the saved London hours and rejects ambiguous local wall times',()=>{
    const time=utc('2026-07-06T07:30:00Z');
    expect(activeKillZones(time,{...hours,london:'09:00-11:00'})).toEqual([]);
    expect(activeKillZones(time,{...hours,london:'08:15-08:45'})[0]?.bounds)
      .toEqual([utc('2026-07-06T07:15:00Z'),utc('2026-07-06T07:45:00Z')]);
    expect(sessionBounds(utc('2026-10-25T12:00:00Z'),'Europe/London','01:30-02:30')).toBeUndefined();
    expect(sessionBounds(utc('2026-03-29T12:00:00Z'),'Europe/London','01:30-02:30')).toBeUndefined();
  });

  it('keeps overlapping configured sessions and uses half-open chart bounds',()=>{
    expect(activeKillZones(utc('2026-07-06T07:30:00Z'),{...hours,asia:'15:00-17:00'})
      .map(({session})=>session.id)).toEqual(['asia','london']);
    const london=marketSessions[1];
    const state=(stamp:string)=>classifyKillZone(utc(stamp),london,hours.london).state;
    expect(state('2026-07-06T06:59:59Z')).toBe('Upcoming');
    expect(state('2026-07-06T07:00:00Z')).toBe('Active');
    expect(state('2026-07-06T09:00:00Z')).toBe('Ended');
    expect(state('2026-07-05T07:30:00Z')).toBe('Closed');
  });
});
