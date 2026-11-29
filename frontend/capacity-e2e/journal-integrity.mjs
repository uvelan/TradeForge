import assert from 'node:assert/strict';
import {chromium,expect} from '@playwright/test';

export async function verifyJournalIntegrity(origin,restart,receipt,fixture){
  const peer=receipt.checks.find(item=>item.ref.view==='comparison');
  assert.ok(peer);
  const countsBefore=fixture('seed');
  assert.equal(countsBefore.journal_entries,501);
  await restart();
  const browser=await chromium.launch();
  try{
    const page=await browser.newPage({baseURL:origin,viewport:{width:1536,height:960}});
    const writes=[],captureReads=[];
    page.on('request',r=>{
      if(r.method()!=='GET'&&new URL(r.url()).pathname.includes('/research/api/'))writes.push([r.method(),new URL(r.url()).pathname]);
      if(r.url().includes('/api/chart-snapshots/'))captureReads.push(new URL(r.url()).pathname);
    });
    const journal=page.getByRole('button',{name:'Learning Journal',exact:true});
    const row=page.locator('.journal-item').filter({hasText:peer.journal.entry});
    async function selectPeer(){
      await journal.click();
      await page.getByRole('combobox',{name:'Pair',exact:true}).selectOption('GBPUSD');
      await expect(row).toBeVisible();
      await expect(page.getByText('1 of 501 entries',{exact:true})).toBeVisible();
    }
    const capturePath='/research/api/chart-snapshots/'+peer.id;
    await page.goto('/');
    await selectPeer();
    assert.deepEqual(captureReads,[],'Listing and filtering must not open captures');
    const shortcut=row.getByRole('button',{name:'Reopen decision replay'});
    const [opened]=await Promise.all([page.waitForResponse(r=>new URL(r.url()).pathname===capturePath),shortcut.press('Enter')]);
    assert.ok(opened.ok(),await opened.text());
    const verified=await opened.json();
    assert.deepEqual(verified.decision_replay,peer.ref);
    assert.deepEqual(verified.lanes.map(lane=>lane.partitions),peer.pins);
    assert.equal(verified.cutoff,peer.cutoff);
    await expect(page.getByLabel('Inspection pane')).toHaveValue(peer.ref.view);
    await expect(page.getByLabel('Selected candle',{exact:true}).locator('time').first()).toHaveAttribute('datetime',new Date(peer.ref.time*1000).toISOString());
    await expect(page.getByLabel('Replay timeline')).toHaveValue(String(peer.ref.position));
    const change=fixture('corrupt',peer.id);
    await selectPeer();
    const [denied]=await Promise.all([page.waitForResponse(r=>new URL(r.url()).pathname===capturePath),shortcut.press('Enter')]);
    assert.equal(denied.status(),409);
    await expect(page.getByRole('alert').filter({hasText:/checksum mismatch/i})).toBeVisible();
    await expect(page.getByRole('heading',{name:'Master Learning Journal'})).toBeVisible();
    const [detail]=await Promise.all([page.waitForResponse(r=>new URL(r.url()).pathname===capturePath),
      row.locator('summary').filter({hasText:'Chart capture details'}).click()]);
    assert.equal(detail.status(),409);
    await expect(row.getByText(/checksum mismatch/i).first()).toBeVisible();
    const countsAfter=fixture('counts');
    assert.deepEqual(countsAfter,countsBefore);
    // Local UI may query analytics via a read-only POST; actual economic/journal tables must stay identical.
    assert.deepEqual(writes.filter(([,path])=>/\/(journal|trades|paper|orders|fills|chart-snapshots)(\/|$)/.test(path)),[]);
    return {controlled:'499 later equal-time Questions; one overwritten bookmark in a disposable copy',
      oldest:peer.journal.entry,peer:peer.ref,pins:peer.pins,cutoff:peer.cutoff,verifiedId:verified.id,
      change,shortcutStatus:denied.status(),detailStatus:detail.status(),countsBefore,countsAfter,writes};
  }finally{await browser.close();}
}
