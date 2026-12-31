import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtempSync, mkdirSync, writeFileSync, rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {checkInstall} from './check-install.mjs';

test('detects manifest, hidden lock and installed version drift before Vite starts', t => {
  const dir = mkdtempSync(join(tmpdir(), 'tf-install-'));
  t.after(() => rmSync(dir, {recursive:true, force:true}));
  const save = (file, value) => writeFileSync(join(dir,file),JSON.stringify(value));
  mkdirSync(join(dir,'node_modules','fixture'),{recursive:true});
  const manifest = {devDependencies: {fixture:'1.0.0'}};
  const pkg = {version:'1.0.0'};
  save('package.json',manifest);
  save('package-lock.json',{packages:{'':manifest,'node_modules/fixture':pkg}});
  save('node_modules/.package-lock.json',{packages:{'node_modules/fixture':pkg}});
  save('node_modules/fixture/package.json',pkg);
  assert.match(checkInstall(dir), /^[a-f0-9]{64}$/);
  save('node_modules/fixture/package.json',{version:'0.9.0'});
  assert.throws(() => checkInstall(dir), /fixture/);
  save('node_modules/fixture/package.json',pkg);
  save('node_modules/.package-lock.json',{packages:{}});
  assert.throws(() => checkInstall(dir), /fixture/);
  save('package.json',{});
  assert.throws(() => checkInstall(dir), /disagree/);
});
