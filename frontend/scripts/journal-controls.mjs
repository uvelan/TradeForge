/** Static Journal discovery. No component execution, provider access or browser required. */
import { createHash } from 'node:crypto';
import { readdirSync, readFileSync } from 'node:fs';
import { join, sep } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import ts from 'typescript';
import {describe, mergeSettings} from './journal-semantics.mjs';

const controls = new Set(['button', 'input', 'select', 'textarea', 'Input', 'SelectControl',
  'Textarea', 'Button', 'IconButton', 'Switch', 'Checkbox', 'Slider', 'Radio', 'Select',
  'NumberField', 'TextField', 'TextArea', 'Choice', 'SearchInput', 'MultiChoiceField',
  'summary', 'a']);
const hash = value => createHash('sha256').update(value).digest('hex').slice(0, 16);
const compact = value => value.replace(/\s+/g, ' ').trim();

function extractRegistry(row, file, add) {
  const key = file + ':' + row.name.getText();
  const value = row.initializer;
  if (key === 'markets/IndiaPages.tsx:views') {
    for (const p of value.properties) {
      for (const venue of ['NSE','BSE']) {
        add('workspace.'+venue.toLowerCase()+'.'+p.name.text, p.initializer.text, {venue, section:p.name.text});
      }
    }
  }
  if (key === 'Drawings.tsx:tools') {
    for (const p of value.expression.properties)
      add('drawing.' + p.name.text, p.initializer.elements[0].text, {anchors: p.initializer.elements[1].text});
  }
  if (key === 'workspaceMenu.ts:menu') {
    for (const item of value.elements) {
      const fields = Object.fromEntries(item.properties.map(p => [p.name.text, p.initializer.text]));
      add('workspace.' + fields.id, fields.name, {});
    }
  }
  if (key === 'ThreeCandleCrt.tsx:filters' || key === 'ThreeCandleCrt.tsx:labels') {
    const family = key.endsWith(':labels') ? 'outcome' : 'filter';
    for (const p of value.properties) add('crt.' + family + '.' + p.name.text.toLowerCase(), p.initializer.text, {});
  }
  if (key === 'ThreeCandleCrt.tsx:modes') {
    for (const m of value.elements) add('crt.confirm.' + m.text.toLowerCase(), m.text, {});
  }
}

// Group declarations sharing the same component, control kind and semantic binding.
// Preserve multiplicity and ambiguous bindings as review gaps instead of inventing runtime IDs.
export function inspectSource(file, source, onControl) {
  const tree = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true);
  if (tree.parseDiagnostics.length) throw Error('Failed to parse ' + file);
  // The Lucide Radio icon is also used inside action buttons. Its name alone
  // must not make it a second, unrelated target for contextual help.
  const icons = new Set();
  for (const statement of tree.statements) {
    if (!ts.isImportDeclaration(statement) || statement.moduleSpecifier.text !== 'lucide-react') continue;
    const bindings = statement.importClause?.namedBindings;
    if (bindings && ts.isNamedImports(bindings)) {
      for (const imported of bindings.elements) icons.add(imported.name.text);
    }
  }
  const rows = new Map();
  function add(id, label, settings) {
    if (!label || rows.has(id)) throw Error('Unknown or duplicate export ' + id);
    const market = settings.venue ? 'India' : /^(crt|terminal|workspace)\./.test(id) ? 'FX'
      : file.startsWith('markets/') ? 'Connected markets' : 'Review scope';
    rows.set(id, {id, label, source: 'frontend/src/' + file, settings, market});
  }
  function walk(n, scope) {
    if ((ts.isFunctionDeclaration(n) || ts.isVariableDeclaration(n)) && n.name && ts.isIdentifier(n.name))
      scope = n.name.text;
    if (ts.isVariableDeclaration(n)) extractRegistry(n, file, add);
    if (ts.isJsxOpeningElement(n) || ts.isJsxSelfClosingElement(n)) {
      const tag = n.tagName.getText();
      if (file === 'App.tsx' && tag === 'SubTabNav') {
        const tabs = n.attributes.properties.find(p => ts.isJsxAttribute(p) && p.name.getText() === 'tabs');
        const array = tabs?.initializer?.expression;
        if (!array || !ts.isArrayLiteralExpression(array)) throw Error('Unknown terminal tab registry');
        for (const item of array.elements) {
          const fields = Object.fromEntries(item.properties.map(p => [p.name.text, p.initializer.text]));
          if (!fields.id) throw Error('Missing terminal tab ID');
          add('terminal.' + fields.id, fields.label, {});
        }
      }
      const attrs = Object.fromEntries(n.attributes.properties.filter(ts.isJsxAttribute).map(p => [
        p.name.getText(), p.initializer ? compact(p.initializer.getText()) : 'true',
      ]));
      if ((controls.has(tag) && !icons.has(tag)) || attrs.onClick || attrs.onKeyDown ||
          /button|switch|checkbox|radio|tab|menuitem|combobox|option/.test(attrs.role || '')) {
        const owner = file.replace(/\.tsx?$/, '').replaceAll('/', '.') + '.' + scope;
        const binding = ['name','id','data-testid','onClick','onChange','checked','value','href',
          'onValueChange','setValues','onKeyDown']
          .find(k => attrs[k]);
        const text = ts.isJsxOpeningElement(n) && ts.isJsxElement(n.parent) ? compact(n.parent.children.filter(ts.isJsxText)
          .map(c => c.text).join(' ')) : '';
        const parent = ts.isJsxOpeningElement(n) ? n.parent.parent : n.parent;
        const field = ts.isJsxElement(parent) && parent.openingElement.tagName.getText() === 'label'
          ? compact(parent.children.flatMap(child => ts.isJsxText(child) ? [child.text]
            : ts.isJsxElement(child) && child.openingElement.tagName.getText() === 'span'
              ? child.children.filter(ts.isJsxText).map(c=>c.text) : []).join(' ')) : '';
        const label = (attrs['aria-label'] || attrs.label || field || attrs.title || attrs.placeholder || text || attrs.name ||
          attrs.id || attrs.checked || attrs.value || tag).replace(/^["']|["']$/g, '') || tag;
        const identity = [tag, attrs.type, binding, binding ? attrs[binding] : label];
        const id = 'control.' + owner + '.' + hash(JSON.stringify(identity));
        // The legacy key uses expressions. Only export the independently sanitized description.
        onControl?.(n, id);
        const {name, settings} = describe(n, tag, field, text, binding, scope);
        const prior = rows.get(id);
        if (prior) mergeSettings(prior.settings, settings);
        else add(id, name, settings);
      }
    }
    ts.forEachChild(n, child => walk(child, scope));
  }
  walk(tree, 'module');
  return [...rows.values()];
}

export function scan(root = fileURLToPath(new URL('../src/', import.meta.url))) {
  return readdirSync(root, {recursive:true}).sort()
    .filter(file => /\.tsx?$/.test(file) && !/\.(test|spec|d)\.tsx?$/.test(file))
    .flatMap(file => inspectSource(file.split(sep).join('/'), readFileSync(join(root, file), 'utf8')));
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url)
  process.stdout.write(JSON.stringify(scan()));
