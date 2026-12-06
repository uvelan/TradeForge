import {expect,type Page,type TestInfo} from '@playwright/test';
import {mkdirSync,writeFileSync} from 'node:fs';
import {join} from 'node:path';

export async function openEditor(page:Page,name:string){
  await page.goto('/');
  await page.getByRole('button',{name:'Strategy Builder',exact:true}).click();
  await page.getByRole('button',{name:'Use Midnight FVG template'}).click();
  await expect(page.getByRole('combobox',{name:'Workflow',exact:true})).toHaveValue('strict');
  await page.getByLabel('Strategy name').fill(name);
  const response=page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname==='/research/api/strategies/v1');
  await page.getByRole('button',{name:'Save strategy',exact:true}).click();
  const saved=await response;expect(saved.ok()).toBeTruthy();
  await expect(page.getByRole('heading',{name:'Evaluate saved strategy'})).toBeVisible();return saved.json();
}
export async function run(page:Page,day:string,pair:string){
  await page.getByLabel('Run instrument').selectOption(pair);
  await page.getByLabel('New York session').fill(day);
  const response=page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname.endsWith('/midnight-runs'));
  await page.getByRole('button',{name:'Run saved strategy'}).click();
  const saved=await response;expect(saved.ok()).toBeTruthy();return saved.json();
}
export async function shot(page:Page,name:string,info:TestInfo){
  const image=await page.screenshot();
  await info.attach(name,{body:image,contentType:'image/png'});
  if(process.env.MIDNIGHT_EVIDENCE_DIR){mkdirSync(process.env.MIDNIGHT_EVIDENCE_DIR,{recursive:true});writeFileSync(join(process.env.MIDNIGHT_EVIDENCE_DIR,name+'.png'),image);}
}
export function record(name:string,value:unknown){
  if(process.env.MIDNIGHT_EVIDENCE_DIR){mkdirSync(process.env.MIDNIGHT_EVIDENCE_DIR,{recursive:true});writeFileSync(join(process.env.MIDNIGHT_EVIDENCE_DIR,name+'.json'),JSON.stringify(value,null,2)+'\n');}
}
