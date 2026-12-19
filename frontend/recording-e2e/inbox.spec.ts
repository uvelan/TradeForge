import { expect, test, type APIRequestContext, type Page } from '@playwright/test';

const root = '/research/api/market/engine/watch';

async function saveRule(request: APIRequestContext, level: number) {
  const { revision } = await (await request.get(root + '/settings')).json();
  const response = await request.post(root + '/settings', { data: {
    revision, enabled: false, rules: [{ name: 'Cross ' + level, kind: 'LEVEL_CROSS', level, direction: 'UP' }],
  } });
  expect(response.ok()).toBeTruthy();
  return (await response.json()).revision;
}

async function seed(request: APIRequestContext) {
  const revision = await saveRule(request, 1.05);
  const { id } = await (await request.post('/api/fixtures/recording-watch')).json();
  const response = await request.post(root + '/scan/' + id, { data: { revision } });
  expect(response.ok()).toBeTruthy();
  const query = root + '/inbox?recording=' + id;
  await expect.poll(async () => (await (await request.get(query)).json()).items.length).toBe(1);
  const [alert] = (await (await request.get(query)).json()).items;
  return { id, alert };
}

async function open(page: Page, id: string) {
  await page.goto('/');
  await page.getByRole('button', { name: 'Market Terminal', exact: true }).click();
  await page.getByRole('tab', { name: 'Recordings' }).click();
  await page.getByLabel('Tick session').selectOption(id);
  await page.getByRole('button', { name: 'Signal monitor', exact: true }).click();
  await expect(page.getByLabel('Tick session')).toHaveValue(id);
  const panel = page.getByRole('region', { name: 'Recording signal monitor' });
  await panel.getByLabel('Selected session only').check();
  await expect(panel.getByRole('article')).toHaveCount(1);
  return panel;
}

test('a new scan with no matches cannot display alerts from previous rule revisions', async ({ page, request }) => {
  const { id } = await seed(request);
  await saveRule(request, 1.5);
  const panel = await open(page, id);
  await panel.getByRole('button', { name: 'Scan selected recording' }).click();
  await expect(panel).toContainText('0 matches', { timeout: 10000 });
  await expect(panel.getByText('COMPLETE', { exact: true })).toHaveCount(1, { timeout: 10000 });
  await expect(panel.getByRole('article')).toHaveCount(0);
  await panel.getByRole('button', { name: 'Show all runs' }).click();
  await expect(panel.getByRole('article')).toHaveCount(1);
});

test('polling a competing review preserves the draft and does not overwrite the newer review', async ({ page, request }) => {
  const { id, alert } = await seed(request);
  const panel = await open(page, id);
  await panel.getByText('Evidence & review').click();
  const input = panel.getByLabel('Review note');
  await input.fill('Still drafting');
  const url = root + '/alerts/' + alert.id;
  expect((await request.post(url + '/review', {
    data: { revision: 0, status: 'REVIEWED', note: 'Another tab' },
  })).ok()).toBeTruthy();
  await expect(panel.getByRole('article')).toContainText('REVIEWED', { timeout: 10000 });
  await expect(input).toHaveValue('Still drafting');
  await expect(panel.getByRole('button', { name: 'Save review' })).toBeDisabled();
  expect((await (await request.get(url)).json()).alert.note).toBe('Another tab');
  await panel.getByRole('button', { name: 'Keep my draft' }).click();
  await panel.getByRole('button', { name: 'Save review' }).click();
  await expect.poll(async () => (await (await request.get(url)).json()).reviews.map(
    (review: {note: string}) => review.note)).toEqual(['Another tab', 'Still drafting']);
});

test('changing the scoped recording immediately removes prior alerts while offline', async ({ page, request }) => {
  const { id } = await seed(request);
  const next = await seed(request);
  const panel = await open(page, id);
  await page.route('**/watch/inbox?**', route =>
    new URL(route.request().url()).searchParams.get('recording') === next.id
      ? route.abort() : route.continue());
  await page.getByLabel('Tick session').selectOption(next.id);
  await expect(panel).toContainText('Inbox offline');
  await expect(panel.getByRole('article')).toHaveCount(0);
});

test('an immediate tick choice survives the initial default selection', async ({page,request})=>{
  const first=await seed(request);
  const second=await seed(request);
  await page.goto('/');
  await page.getByRole('button',{name:'Market Terminal',exact:true}).click();
  // Select as soon as the options are committed, before the initial passive effects can run.
  await page.evaluate(id=>{
    const observer=new MutationObserver(()=>{
      const select=document.querySelector<HTMLSelectElement>('.engine-session select');
      if(!select||!Array.from(select.options).some(o=>o.value===id))return;
      observer.disconnect();
      select.dataset.initial=select.value;
      select.value=id;
      select.dispatchEvent(new Event('change',{bubbles:true}));
    });
    observer.observe(document.body,{childList:true,subtree:true});
  },first.id);
  await page.getByRole('tab',{name:'Recordings'}).click();
  const select=page.getByLabel('Tick session');
  await expect(select).toHaveAttribute('data-initial',second.id);
  await page.getByRole('button',{name:'Signal monitor',exact:true}).click();
  await page.getByLabel('Selected session only').check();
  await expect(select).toHaveValue(first.id);
  await expect(page.getByRole('article',{name:'EURUSD alert '+first.alert.id,exact:true})).toBeVisible();
});

test('a delayed scan result cannot open over another recording', async ({ page, request }) => {
  const first = await seed(request);
  const second = await seed(request);
  const panel = await open(page, first.id);
  const started = Promise.withResolvers<string>();
  const release = Promise.withResolvers<void>();
  await page.route('**/watch/scan/*', async route => {
    const response = await route.fetch({timeout:10000}).catch(error => {
      started.reject(error);
      throw error;
    });
    started.resolve(new URL(route.request().url()).pathname);
    await release.promise;
    await route.fulfill({ response });
  });
  const scan = panel.getByRole('button', { name: 'Scan selected recording' });
  const secondAlert = panel.getByRole('article', { name: 'EURUSD alert ' + second.alert.id, exact: true });
  try {
    const [,path] = await Promise.all([scan.click(),started.promise]);
    expect(path).toBe(root + '/scan/' + first.id);
    await page.getByLabel('Tick session').selectOption(second.id);
    await expect(secondAlert).toBeVisible();
  } finally {
    release.resolve();
  }
  await expect(scan).toBeEnabled();
  await expect(panel.getByText(/Opened run #/)).toHaveCount(0);
  await expect(secondAlert).toBeVisible();
});
