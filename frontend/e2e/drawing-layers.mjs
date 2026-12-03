export const drawingLayers = page => page.locator('.drawing-layer-name');
export const drawingLayer = (page, id) => page.locator(`.drawing-layer-name[data-drawing-id="${id}"]`);
export const selectedDrawing = page => page.locator('.drawing-layer-name[aria-pressed="true"]');

export async function selectDrawing(page, id) {
  const row = drawingLayer(page, id);
  if (await row.getAttribute('aria-pressed') !== 'true') await row.click();
}
