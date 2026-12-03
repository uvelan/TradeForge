import {chromium} from '../../frontend/node_modules/playwright/index.mjs';
const browser=await chromium.launch();
try {
 const p=await browser.newPage({viewport:{width:1366,height:768}});
 const nav=n=>p.locator('aside.sidebar').getByRole('button',{name:n,exact:true}).click();
 const button=n=>p.getByRole('button',{name:n,exact:true});
 await p.goto('http://127.0.0.1:4377');
 await nav('Settings');
 const density=p.locator('select').filter({has:p.locator('option[value=comfortable]')});
 const zone=p.locator('.timezone-picker select');
 await density.selectOption('comfortable');await zone.selectOption('UTC');await p.reload();
 console.log('Reload',await density.inputValue(),await zone.inputValue());
 await p.getByLabel('Preset name',{exact:true}).fill('Evaluator');
 await button('Save current workspace').click();
 console.log('Preset',await p.evaluate(()=>JSON.parse(localStorage.getItem('tradeforge.presets.v1'))[0].preferences));
 p.once('dialog',d=>d.accept());
 await Promise.all([p.waitForNavigation(),button('Restore default preferences').click()]);
 console.log('Reset',await density.inputValue(),await zone.inputValue());
 await nav('Market Terminal');
 await p.locator('.workspace-panel-options > summary').click();
 console.log('Dock left geometry',await p.getByText('Dock left',{exact:true}).boundingBox());
 await p.getByLabel('Inspector dock side',{exact:true}).selectOption('left');
 console.log('Alternate dock',await p.locator('.panel-workspace').getAttribute('data-dock-side'));
} finally {await browser.close()}


