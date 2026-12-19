/** Public teaching data from declarations only. Never serialize an expression, href or field value. */
import ts from 'typescript';

const compact = value => value.replace(/\s+/g, ' ').trim();
function caption(value) {
  if (!value) return;
  const s = compact(value);
  if (!s || s.length > 84 || !/[\p{L}]/u.test(s) || /[{}<>\x60$@/\\%=]|:\/\/|\w+\.\w{2,}|[A-Za-z0-9_+-]{24}|\d{8}/.test(s) ||
      /secret|passw|bearer|credential|token|api.?key|private|auth|cookie|webhook|pin code|ssh|chat.?id/i.test(s)) return;
  return s;
}

function init(attr) {
  let value = attr?.initializer;
  if (value && ts.isJsxExpression(value)) value = value.expression;
  while (value && (ts.isAsExpression(value) || ts.isParenthesizedExpression(value))) value = value.expression;
  return value;
}
const literal = node => node && ts.isStringLiteralLike(node) ? node.text : undefined;
function number(node) {
  if (!node) return;
  const value = ts.isPrefixUnaryExpression(node) && node.operator === ts.SyntaxKind.MinusToken &&
    ts.isNumericLiteral(node.operand) ? '-' + node.operand.text : ts.isNumericLiteral(node) ? node.text : literal(node);
  if (value && /^-?\d{1,10}(\.\d{1,8})?$/.test(value)) return value;
}

// An explicit vocabulary keeps arbitrary option strings and identifiers out of the index.
const publicChoices = new Set(('BUY SELL LONG SHORT BOTH NONE ANY ALL AND OR YES NO UP DOWN HIGH LOW OPEN CLOSE ' +
  'ASK BID MID FX INR USD NSE BSE CASH PAPER RESEARCH DEMO LIVE SYSTEM SECONDS ELIGIBLE_BARS ' +
  'LIMIT MARKET STOP STOP_LIMIT DAILY WEEKLY MONTHLY STANDALONE CONSOLIDATED BULLISH BEARISH').split(' '));
function choicesFor(n, options) {
  let values;
  if (options && ts.isArrayLiteralExpression(options)) values = options.elements.map(literal);
  else if (ts.isJsxOpeningElement(n) && ['SelectControl','select'].includes(n.tagName.getText())) {
    values = n.parent.children.filter(c => !ts.isJsxText(c) || c.text.trim()).map(c => {
      if (!ts.isJsxElement(c) || c.openingElement.tagName.getText() !== 'option') return;
      const attr = c.openingElement.attributes.properties.find(a => ts.isJsxAttribute(a) && a.name.getText() === 'value');
      return attr ? literal(init(attr)) : c.children.length === 1 && ts.isJsxText(c.children[0]) ? c.children[0].text.trim() : undefined;
    });
  }
  return values?.length && values.length <= 16 && values.every(v => publicChoices.has(v) || /^[MHDW]\d{1,3}$/.test(v))
    ? values : [];
}

const flags = {busy:'busy', loading:'loading', saving:'saving', disabled:'disabled', locked:'locked',
  pending:'pending', ready:'ready', valid:'valid', enabled:'enabled', active:'active', running:'running',
  paused:'paused', configured:'configured', connected:'connected', readOnly:'read-only', open:'open'};
function condition(node) {
  if (!node) return;
  if (ts.isIdentifier(node) && Object.hasOwn(flags, node.text)) return flags[node.text];
  if (ts.isPrefixUnaryExpression(node) && node.operator === ts.SyntaxKind.ExclamationToken && ts.isIdentifier(node.operand)) {
    const flag = condition(node.operand);
    if (flag) return 'not ' + flag;
  }
  if (ts.isBinaryExpression(node) && node.operatorToken.kind === ts.SyntaxKind.BarBarToken) {
    const a = condition(node.left), b = condition(node.right);
    if (a && b && a.length+b.length < 52) return a + ' or ' + b;
  }
}

const handlers = {onClick:'Click', onChange:'Change', onValueChange:'Edit', setValues:'Select',
  onKeyDown:'Key press', onInput:'Input', onSubmit:'Submit'};
const verbs = {
  save:'saving changes', load:'loading data', open:'opening a view', close:'closing a view', reset:'a reset',
  clear:'clearing a selection or value', add:'adding an item', remove:'removal', delete:'deletion',
  cancel:'cancellation', retry:'a retry', select:'selection', pick:'selection', refresh:'a refresh',
  run:'running an action', start:'starting a task', stop:'stopping a task', pause:'a pause', resume:'resuming a task',
  search:'a search', filter:'filtering', toggle:'a toggle', update:'an update', set:'an update',
  export:'an export', import:'an import', copy:'a copy', apply:'applying a change',
  next:'moving forward', previous:'moving back', back:'moving back', latest:'showing the latest item',
  older:'earlier entries', newer:'later entries', inspect:'inspection', review:'a review',
  replay:'a replay', download:'a download', reload:'reloading', check:'a check', create:'creation',
  enable:'enabling a feature', disable:'disabling a feature', record:'recording an event',
};
function labelAction(label) {
  const verb = label?.split(/\s/)[0].toLowerCase();
  if (Object.hasOwn(verbs, verb)) return 'The label suggests ' + verbs[verb] + '.';
}
function action(node) {
  if (!node) return;
  if (ts.isArrowFunction(node)) {
    node = node.body;
    if (ts.isVoidExpression(node)) node = node.expression;
    if (!ts.isCallExpression(node)) return;
    node = node.expression;
  }
  if (ts.isPropertyAccessExpression(node)) node = node.name;
  if (!ts.isIdentifier(node)) return;
  const verb = /^(?:on|handle)?([A-Za-z][a-z]*)(?=[A-Z]|$)/.exec(node.text)?.[1]?.toLowerCase();
  if (Object.hasOwn(verbs, verb)) return 'The handler suggests ' + verbs[verb] + '.';
}

export function describe(n, tag, field, text, binding, scope) {
  const attrs = new Map(n.attributes.properties.filter(ts.isJsxAttribute).map(a => [a.name.getText(), a]));
  const value = k => init(attrs.get(k));
  const spread = n.attributes.properties.some(ts.isJsxSpreadAttribute);
  const custom = /^[A-Z]/.test(tag);
  const labels = [literal(value('aria-label')),literal(value('label')),field,literal(value('title')),text];
  const label = labels.map(caption).find(Boolean);
  const limits = {};
  let dynamic = spread || attrs.has('key') || !label || ['label','aria-label'].some(k => attrs.has(k) && !literal(value(k)));
  if (ts.isJsxOpeningElement(n) && n.parent.children.some(ts.isJsxExpression)) dynamic = true;
  if (ts.findAncestor(n, a => ts.isCallExpression(a) && ts.isPropertyAccessExpression(a.expression) &&
      ['map','flatMap'].includes(a.expression.name.text))) dynamic = true;
  for (const key of ['min','max','step','minLength','maxLength']) {
    if (!attrs.has(key)) continue;
    const bound = key === 'step' && literal(value(key)) === 'any' ? 'any' : number(value(key));
    if (bound) limits[key] = bound;
    else dynamic = true;
  }
  const choices = choicesFor(n, value('options'));
  const select = ['Choice','Select','SelectControl','select','MultiChoiceField'].includes(tag);
  if ((select || attrs.has('options')) && !choices.length) dynamic = true;
  const events = Object.keys(handlers).filter(k => attrs.has(k));
  const trigger = events.map(k => handlers[k]).join(' / ') || (tag === 'summary' ? 'Disclosure'
    : tag === 'a' && attrs.has('href') ? 'Follow link' : 'No explicit handler');
  const type = literal(value('type'));
  const intent = events.length === 1 && action(value(events[0]));
  const description = (events.includes('onClick') && labelAction(label)) || intent ||
    (tag === 'summary' ? 'Expands or collapses the associated details.'
    : tag === 'a' && attrs.has('href') ? 'Offers a link or download.'
    : select ? 'Offers a choice from the available options.'
    : type === 'checkbox' || type === 'radio' ? 'Changes a selection.'
    : type === 'number' || tag === 'NumberField' ? 'Accepts a numeric value.'
    : type === 'submit' ? 'Requests form submission.'
    : events.includes('onClick') ? 'Click calls the screen’s action handler.'
    : events.includes('onKeyDown') ? 'Key presses go to the screen’s keyboard handler.'
    : events.length ? 'Edits go to the screen’s change handler.' : 'Check the rendered control for its behavior.');
  const rules = [];
  for (const key of ['disabled','aria-disabled','readOnly']) {
    if (!attrs.has(key)) continue;
    const v = value(key);
    const meaning = key === 'disabled' ? 'Disabled' : key === 'readOnly' ? 'Read-only' : 'Marked unavailable';
    if (!attrs.get(key).initializer || v?.kind === ts.SyntaxKind.TrueKeyword || literal(v) === 'true') rules.push(meaning + '.');
    else if (v?.kind !== ts.SyntaxKind.FalseKeyword && literal(v) !== 'false') {
      const when = condition(v);
      rules.push(meaning + (when ? ' when ' + when : ' depending on screen state') + '.');
      dynamic = true;
    }
  }
  const availability = rules.join(' ') || (custom || spread ? 'Check availability on the screen.' : 'No local restriction declared.');
  const name = label || (custom ? 'Custom control' : 'Control');
  const settings = {tag, component:scope, binding:binding || null, labels:[name], occurrences:1,
    needsReview:custom || !binding || dynamic, dynamic, link:custom ? 'component' : 'element',
    trigger, action:description, availability, limits, choices};
  if (value('disabled') && ts.isIdentifier(value('disabled')) && condition(value('disabled')))
    settings.disabled = '{'+value('disabled').text+'}';
  if (value('options') && ts.isIdentifier(value('options')) && value('options').text === 'directions')
    settings.options = '{directions}';
  return {name, settings};
}

export function mergeSettings(prior, next) {
  prior.occurrences++;
  prior.needsReview = prior.dynamic = true;
  if (!prior.labels.includes(next.labels[0])) prior.labels.push(next.labels[0]);
  for (const [key, fallback] of Object.entries({action:'Behavior varies by instance.', trigger:'Varies',
    availability:'Availability varies by instance.', limits:{}, choices:[], disabled:undefined, options:undefined})) {
    if (JSON.stringify(prior[key]) !== JSON.stringify(next[key])) {
      if (fallback === undefined) delete prior[key];
      else prior[key] = fallback;
    }
  }
}
