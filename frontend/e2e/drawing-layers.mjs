export const drawingLayers = page => page.locator('.drawing-layer-name');
export const drawingLayer = (page, id) => page.locator(`.drawing-layer-name[data-drawing-id="${id}"]`);
export const selectedDrawing = page => page.locator('.drawing-layer-name[aria-pressed="true"]');

// Fixed chart coordinates must start with an empty hit-test surface across all frames.
export async function clearDemoDrawingFixture(request) {
  const endpoint = '/research/api/drawings?scope=DEMO:EURUSD:M5&shared=true';
  const snapshot = await (await request.get(endpoint)).json();
  if (!snapshot.items.length) return;
  const response = await request.post(endpoint, {data: {...snapshot, items: []}});
  if (!response.ok()) throw Error('Could not reset the isolated DEMO drawing fixture');
}

export async function selectDrawing(page, id) {
  const row = drawingLayer(page, id);
  if (await row.getAttribute('aria-pressed') !== 'true') await row.click();
}

export async function chooseDrawingTool(page, kind) {
  await page.getByLabel('Choose drawing tool').click();
  await page.getByRole('group', {name: 'Drawing tools', exact: true}).locator('button[data-tool="'+kind+'"]').click();
}
