import type {Locator, Page} from '@playwright/test';

export async function openIndicatorLibrary(scope: Page | Locator) {
  const library = scope.locator('.indicator-library');
  if (await library.getAttribute('open') === null) await library.locator('summary').click();
  return library;
}

export async function addIndicator(scope: Page | Locator, id: string) {
  const library = await openIndicatorLibrary(scope);
  await stageIndicator(library, id);
  await library.getByRole('button', {name:'Enable indicator', exact:true}).click();
}

export async function stageIndicator(scope: Page | Locator, id: string, query = id) {
  const trigger = scope.getByRole('combobox', {name: 'Add indicator', exact: true});
  const popup = trigger.page().locator('.tf-options-popup:popover-open');
  await trigger.click();
  await popup.getByRole('combobox').fill(query);
  await popup.locator('[role="option"][data-value="' + id + '"]').click();
  await popup.getByRole('button', {name: 'Done', exact: true}).click();
}
