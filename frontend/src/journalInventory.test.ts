import { expect, test } from 'vitest';
import { inspectSource, scan } from '../scripts/journal-controls.mjs';

test('identities follow the binding when an action is relabeled or moved', () => {
  const source = 'function Box(){return <button onClick={save}>Save</button>}';
  const [a] = inspectSource('Box.tsx', source);
  const [b] = inspectSource('Box.tsx', '\n' + source.replace('Save','Store'));
  expect(a.id).toEqual(b.id);
  expect(b.label).toEqual('Store');
  expect(inspectSource('Box.tsx',source.replace('save','cancel'))[0].id).not.toEqual(a.id);
});

test('unresolved controls stay visible and duplicate declarations are counted', () => {
  const input = '<Input checked={row.active} onChange={toggle}/>';
  const [row] = inspectSource('Demo.tsx', 'function Panel(){ return <>' + input + input + '</>}');
  expect(row.settings).toMatchObject({needsReview:true,occurrences:2});
  expect(() => inspectSource('Demo.tsx','<button>')).toThrow('parse');
});

test('wrapper settings, captions, disclosures and keyboard actions are inventoried', () => {
  const rows = inspectSource('Panel.tsx', `function Panel(){return <>
    <Choice label="Direction" options={directions} value={side} onChange={pick} disabled={locked}/>
    <label><span>Units</span><Input value={qty}/></label>
    <summary>Disclosure</summary><div onKeyDown={move}>Move</div>
    <SearchInput label="Lookup" onValueChange={search}/>
    <TextArea label="Review" onChange={write}/>
  </>}`);
  expect(rows.map(r=>r.label)).toEqual(['Direction','Units','Disclosure','Move','Lookup','Review']);
  expect(rows[0].settings).toMatchObject({options:'{directions}',disabled:'{locked}',link:'component',
    trigger:'Change',availability:'Disabled when locked.',dynamic:true,needsReview:true});
  expect(rows[3].settings.binding).toBe('onKeyDown');
  expect(rows[4].settings.binding).toBe('onValueChange');
});

test('the current app exposes registered tools, CRT variants, navigation and controls', () => {
  const rows=scan();
  const ids=new Set(rows.map(row => row.id));
  expect(ids.size).toBe(rows.length);
  for (const key of ['drawing.fvg','drawing.risk-reward','workspace.journal','crt.filter.nested',
    'terminal.paper','terminal.markets','crt.confirm.cisd','crt.outcome.no_prior_smt']) expect(ids.has(key)).toBe(true);
  expect(rows.some(row => row.id.startsWith('control.markets.'))).toBe(true);
  const controls = rows.filter(row => row.id.startsWith('control.'));
  expect(controls.every(({settings:s}) => s.action && s.trigger && s.availability && Array.isArray(s.choices)
    && typeof s.dynamic === 'boolean' && (s.link === 'element' || s.link === 'component'))).toBe(true);
  for (const venue of ['nse','bse']) {
    for (const id of [...ids].filter(k=>/^workspace\.\w+$/.test(k))) {
      expect(ids.has(id.replace('workspace.', 'workspace.'+venue+'.'))).toBe(true);
    }
  }
  expect(rows.every(row => row.source.startsWith('frontend/src/'))).toBe(true);
}, 20000);
