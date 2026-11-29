import {expect,type Page} from '@playwright/test';
import {readFile} from 'node:fs/promises';
import {execFileSync} from 'node:child_process';
import {resolve} from 'node:path';

export async function downloadScanPage(page:Page,format:'CSV'|'JSON',number:number){
  const arrived=page.waitForEvent('download');
  await page.getByRole('button',{name:'Export page as '+format}).click();
  const file=await arrived;
  expect(file.suggestedFilename()).toBe('smt-scan-page-'+number+'.'+format.toLowerCase());
  const body=await readFile((await file.path())!,'utf8');
  if(format==='JSON')return JSON.parse(body);
  // Parse the downloaded bytes independently of the application's CSV writer.
  const python=process.env.TRADEFORGE_E2E_PYTHON??resolve('..','.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python');
  return JSON.parse(execFileSync(python,['-c','import csv, io, json, sys; print(json.dumps(list(csv.reader(io.StringIO(sys.stdin.read())))))'],{input:body,encoding:'utf8'}));
}

