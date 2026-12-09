import {expect, type Page} from '@playwright/test';

export async function openInspector(page: Page, section: 'Drawing layers' | 'Evidence' | 'Provenance' | 'Journal') {
  const settings = page.getByRole('dialog', {name: section + ' settings', exact: true});
  if (!await settings.isVisible()) {
    const trigger = section === 'Evidence' ? page.getByRole('button', {name: 'Inspect evidence', exact: true})
      : section === 'Drawing layers' ? page.getByRole('button', {name: 'Drawing layers', exact: true})
      : page.getByRole('navigation', {name: 'Inspector views'}).getByRole('button', {name: section, exact: true});
    await trigger.press('Enter');
    await expect(settings).toBeVisible();
  }
  return settings;
}
