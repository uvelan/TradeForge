import {readFileSync, realpathSync} from 'node:fs';
import {resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createHash} from 'node:crypto';
import {isDeepStrictEqual} from 'node:util';

const root = fileURLToPath(new URL('../', import.meta.url));
const parse = file => JSON.parse(readFileSync(file, 'utf8'));

export function checkInstall(directory = root) {
  const modules = resolve(directory, 'node_modules');
  if (realpathSync(modules) !== resolve(realpathSync(directory), 'node_modules')) {
    throw new Error('Use a dedicated node_modules directory in this worktree.');
  }
  const manifest = parse(resolve(directory, 'package.json'));
  const lock = readFileSync(resolve(directory, 'package-lock.json'));
  const expected = JSON.parse(lock).packages;
  const installed = parse(resolve(modules, '.package-lock.json')).packages;
  for (const group of ['dependencies', 'devDependencies']) {
    if (!isDeepStrictEqual(manifest[group], expected[''][group])) {
      throw new Error('package.json and package-lock.json disagree.');
    }
    for (const name of Object.keys(manifest[group] ?? {})) {
      const location = 'node_modules/' + name;
      const version = expected[location]?.version;
      if (!version || version !== manifest[group][name]) {
        throw new Error('Resolved version for ' + name + ' must match exact pin ' + manifest[group][name] + '.');
      }
      if (installed[location]?.version !== version ||
          parse(resolve(modules, name, 'package.json')).version !== version) {
        throw new Error('Unexpected installation for ' + name + ' (expected ' + version + ').');
      }
    }
  }
  return createHash('sha256').update(lock).digest('hex');
}

if (import.meta.main) {
  try {
    console.log('Frontend lock', checkInstall());
  } catch (error) {
    console.error(error.message);
    console.error('Stop the terminal and run npm ci in a dedicated frontend directory. No packages were changed.');
    process.exitCode = 1;
  }
}
