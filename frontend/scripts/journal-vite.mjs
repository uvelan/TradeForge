/** Add Journal links before JSX lowering, with no dependency on the dev server at runtime. */
import {relative, resolve, sep} from 'node:path';
import MagicString from 'magic-string';
import ts from 'typescript';
import {inspectSource} from './journal-controls.mjs';

// These wrappers destructure props or spread them onto a shared child. Forward just the
// caller's marker to that child. A secondary button (e.g. clear search) retains its own ID.
const forwards = new Map([
  ['FormControls.tsx:Input', 'input'], ['FormControls.tsx:SelectControl', 'select'],
  ['FormControls.tsx:Textarea', 'textarea'], ['FormControls.tsx:SearchInput', 'Input'],
  ['components.tsx:Select', 'SelectControl'], ['components.tsx:TextField', 'Input'],
  ['components.tsx:TextArea', 'Textarea'], ['StrategyRules.tsx:NumberField', 'Input'],
  ['StrategyRules.tsx:Choice', 'SelectControl'], ['SearchableDropdowns.tsx:MultiChoiceField', 'button'],
]);

export function instrument(file, source) {
  const code = new MagicString(source);
  const forwarded = new Set();
  inspectSource(file, source, (node, id) => {
    if (!/^control\.[\w.$-]+$/.test(id) || node.attributes.properties.some(a =>
      ts.isJsxAttribute(a) && a.name.getText() === 'data-tf-method')) throw Error('Invalid or duplicate Journal marker in ' + file);
    const owner = ts.findAncestor(node, ts.isFunctionDeclaration);
    const key = file + ':' + owner?.name?.text;
    let marker = JSON.stringify(id);
    if (forwards.get(key) === node.tagName.getText() && (owner.name.text !== 'MultiChoiceField' ||
        node.attributes.properties.some(a => ts.isJsxAttribute(a) && a.name.getText() === 'role' && a.initializer?.text === 'combobox'))) {
      const names = owner.parameters[0]?.name;
      if (!names || !ts.isObjectBindingPattern(names) || forwarded.has(key) || owner.getText().includes('__tfMethod'))
        throw Error('Ambiguous Journal forwarding in ' + key);
      forwarded.add(key);
      code.appendLeft(names.getStart()+1, '"data-tf-method":__tfMethod,');
      marker = '{__tfMethod ?? ' + marker + '}';
    }
    code.appendLeft(node.attributes.end, ' data-tf-method=' + marker);
  });
  if (!code.hasChanged()) return null;
  return {code:code.toString(), map:code.generateMap({hires:true, source:file.split('/').at(-1),includeContent:true})};
}

export function journalControls() {
  let root;
  return {
    name:'tradeforge-journal-controls',
    enforce:'pre',
    configResolved(config) { root = resolve(config.root,'src'); },
    transform(code, id) {
      if (id.startsWith('\0') || /[?&](raw|url|inline)\b/.test(id)) return null;
      const file = relative(root, id.split('?')[0]).split(sep).join('/');
      if (!/^[\w./-]+\.tsx$/.test(file) || file.startsWith('../') || /\.(test|spec|d)\.tsx$/.test(file)) return null;
      return instrument(file, code);
    },
  };
}
