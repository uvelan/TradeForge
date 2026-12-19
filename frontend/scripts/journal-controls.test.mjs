import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {test} from 'node:test';
import {fileURLToPath} from 'node:url';
import ts from 'typescript';
import {inspectSource, scan} from './journal-controls.mjs';
import {instrument, journalControls} from './journal-vite.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));
const src = join(root,'src');
const inspect = source => inspectSource('Demo.tsx','function Panel(){return <>' + source + '</>}');

test('a decorative Lucide Radio leaves help on its parent button, while real controls remain', () => {
  const source = `import {Radio, Radio as Input} from 'lucide-react';
    function Example(){return <><button onClick={follow}><Radio/>Follow</button>
      <Input aria-hidden="true"/><Radio onClick={toggle}/><input type="radio" name="choice"/></>}`;
  const rows = inspectSource('Demo.tsx',source);
  assert.deepEqual(rows.map(r=>r.settings.tag),['button','Radio','input']);
  assert.equal(instrument('Demo.tsx',source).code.match(/data-tf-method=/g).length,3);
  const controls = inspectSource('Demo.tsx',source.replace('lucide-react','@mui/material'));
  assert.deepEqual(controls.map(r=>r.settings.tag),['button','Radio','Input','Radio','input']);
});

test('public metadata preserves legacy keys and explains only supported facts', () => {
  const [row] = inspectSource('Box.tsx','function Box(){return <button onClick={save}>Save</button>}');
  assert.equal(row.id, 'control.Box.Box.d5266e1a0c300d35');
  assert.match(row.settings.action, /saving/);
  const [units, direction, venue] = inspect(`
    <Input min={-2} max="22" step={0.5} disabled={busy || !ready} type="number" aria-label="Units"/>
    <Choice label="Direction" options={['BUY','SELL'] as const} onChange={pick}/>
    <select aria-label="Venue"><option value="NSE">NSE</option><option>BSE</option></select>`);
  assert.deepEqual(units.settings.limits, {min:'-2', max:'22', step:'0.5'});
  assert.equal(units.settings.availability, 'Disabled when busy or not ready.');
  assert.equal(direction.settings.link, 'component');
  assert.deepEqual(direction.settings.choices, ['BUY','SELL']);
  assert.deepEqual(venue.settings.choices, ['NSE','BSE']);
  assert.equal(venue.settings.link, 'element');
});

test('no expression text, secrets, addresses, private limits or unknown enum values are exported', () => {
  const rows = inspect(`
    <a href="https://example.test/key">https://example.test/private</a>
    <Input placeholder="sensitive" title="Authorization: Bearer 123" name="internal" value="sensitive" />
    <button onClick={()=>save('sensitive')} disabled={isPrivate(secretValue)}>{payload.user}</button>
    <Choice label={payload.user} options={['BUY','sensitive']} onChange={e=>send(email,e)}/>
    <NumberField min={sensitive} max={payload.total} label="Cost" {...privateData}/>
    <button title="mailto:user@example.test" onClick={login}>API key</button>`);
  assert.doesNotMatch(JSON.stringify(rows), /example|private|https|bearer|sensitive|secret|payload|internal|email|api key/i);
  assert.ok(rows.every(r => r.settings.needsReview));
  assert.deepEqual(rows[3].settings.choices, []);
  assert.deepEqual(rows[4].settings.limits, {});
});

test('ambiguous controls retain multiplicity and never promise one of several different bounds', () => {
  const [row] = inspect('<input name="size" max="9" disabled/><input name="size" max="45" />');
  assert.deepEqual(row.settings.limits, {});
  assert.equal(row.settings.occurrences,2);
  assert.equal(row.settings.dynamic,true);
  assert.equal(row.settings.needsReview,true);
  assert.match(row.settings.availability,/varies/);
});

test('all TSX occurrences have identical inventory and build keys, including shared fields', () => {
  const plugin = journalControls();
  plugin.configResolved({root});
  const all = scan(src);
  const index = readFileSync(join(root,'../research_backend/app/method_index.jsonl'),'utf8')
    .trim().split('\n').slice(1).map(line=>JSON.parse(line)).filter(r=>r.source.startsWith('frontend/src/'));
  const published = new Map(index.map(r=>[r.id,r]));
  assert.equal(published.size,all.length);
  for (const row of all) {
    const item = published.get(row.id);
    assert.ok(item, row.id);
    assert.deepEqual([item.label,item.source,item.market,item.settings??{}],
      [row.label,row.source,row.market,row.settings],row.id);
  }
  const records = all.filter(r => r.id.startsWith('control.'));
  const expected = new Map(records.map(r => [r.id, r.settings.occurrences]));
  const actual = new Map();
  let wrappers = 0;
  for (const path of new Set(records.map(r => r.source.slice('frontend/src/'.length)))) {
    const file = join(src,path);
    const transformed = plugin.transform(readFileSync(file,'utf8'),file+'?t=1');
    assert.ok(transformed.map.mappings.length);
    const tree = ts.createSourceFile(path, transformed.code, ts.ScriptTarget.Latest, true);
    assert.equal(tree.parseDiagnostics.length, 0, path);
    function walk(n) {
      if (ts.isJsxAttribute(n) && n.name.getText()==='data-tf-method') {
        let marker = n.initializer;
        if (ts.isJsxExpression(marker)) {
          const {left,operatorToken,right} = marker.expression;
          assert.equal(left.text,'__tfMethod');
          assert.equal(operatorToken.kind,ts.SyntaxKind.QuestionQuestionToken);
          assert.match(ts.findAncestor(n,ts.isFunctionDeclaration).parameters[0].name.getText(),/"data-tf-method":__tfMethod/);
          wrappers++;
          marker = right;
        }
        assert.ok(ts.isStringLiteral(marker));
        actual.set(marker.text,(actual.get(marker.text) || 0)+1);
      }
      ts.forEachChild(n,walk);
    }
    walk(tree);
  }
  assert.equal(wrappers,10);
  assert.deepEqual(actual,expected);
});

test('no instrumentation of assets, test fixtures or external files and no silent misbinding', () => {
  const plugin = journalControls();
  plugin.configResolved({root});
  const source = 'const x=<button/>';
  for (const id of [join(src,'a.test.tsx'),join(src,'a.tsx?raw'),join(root,'other.tsx'),'\0virtual.tsx'])
    assert.equal(plugin.transform(source,id),null);
  assert.match(instrument('Demo.tsx',source).code,/<button data-tf-method="control\.Demo\.x\./);
  assert.throws(()=>instrument('Demo.tsx','const x=<button>'),/parse/);
  assert.throws(()=>instrument('Demo.tsx','const x=<button data-tf-method="spoof"/>'),/duplicate/);
});
