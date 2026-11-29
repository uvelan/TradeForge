import assert from 'node:assert/strict';
import {chromium,expect} from '@playwright/test';

async function revisePass(page,pass,fixture,countsBefore){
  const writes=[];
  const onRequest=r=>{
    if(r.method()!=='GET')writes.push([r.method(),new URL(r.url()).pathname]);
  };
  page.on('request',onRequest);
  try{
    await page.getByRole('combobox',{name:'Pair',exact:true}).selectOption('EURUSD');
    await page.getByRole('combobox',{name:'Decision',exact:true}).selectOption('Pass');
    const search=page.getByLabel('Search journal');
    const detail=async id=>{
      const response=await page.request.get('/research/api/journal/entries/'+id);
      assert.ok(response.ok());
      return response.json();
    };
    const original=await detail(pass.journal.entry);
    const chain=[original];
    for(const reason of ['First correction: the executable hour was incomplete.','Second correction: the recorded spread was unavailable.']){
      const previous=chain.at(-1);
      const row=page.locator('.journal-item').filter({has:page.getByText(previous.id,{exact:true})});
      await row.getByRole('button',{name:'Revise entry'}).click();
      const field=page.getByLabel('Observation / explanation');
      await expect(field).toHaveValue(previous.content);
      await field.fill(reason);
      const [added]=await Promise.all([page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname==='/research/api/journal'),
        page.getByRole('button',{name:'Append to journal'}).click()]);
      assert.equal(added.status(),201);
      const corrected=await detail((await added.json()).id);
      assert.equal(corrected.supersedes,previous.id);
      assert.equal(corrected.snapshot_id,pass.id);
      assert.equal(corrected.content,reason);
      assert.deepEqual(await detail(previous.id),previous);
      chain.push(corrected);
      const [filtered]=await Promise.all([page.waitForResponse(r=>{
        const u=new URL(r.url());
        return u.pathname==='/research/api/journal/page'&&u.searchParams.get('decision')==='Pass'&&u.searchParams.get('q')===reason;
      }),search.fill(reason)]);
      const result=await filtered.json();
      assert.equal(result.matching,1,'Corrected reason must be discoverable as Pass: '+JSON.stringify({reason,total:result.total,matching:result.matching,id:corrected.id}));
      assert.deepEqual(result.items.map(e=>[e.id,e.decision_summary?.kind]),[[corrected.id,'Pass']]);
      await expect(page.getByText(reason,{exact:true})).toBeVisible();
    }
    const capturePath='/research/api/chart-snapshots/'+pass.id;
    const [response]=await Promise.all([page.waitForResponse(r=>new URL(r.url()).pathname===capturePath),
      page.getByRole('button',{name:'Reopen decision replay'}).press('Enter')]);
    assert.ok(response.ok());
    const capture=await response.json();
    assert.equal(capture.id,pass.id);
    assert.deepEqual(capture.decision_replay,pass.ref);
    assert.deepEqual(capture.lanes.map(lane=>lane.partitions),pass.pins);
    assert.equal(capture.cutoff,pass.cutoff);
    await expect(page.getByLabel('Inspection pane')).toHaveValue(pass.ref.view);
    await expect(page.getByLabel('Selected candle',{exact:true}).locator('time').first()).toHaveAttribute('datetime',new Date(pass.ref.time*1000).toISOString());
    await expect(page.getByLabel('Replay timeline')).toHaveValue(String(pass.ref.position));
    const countsAfter=fixture('counts');
    assert.deepEqual(countsAfter,{...countsBefore,journal_entries:countsBefore.journal_entries+2});
    const economicOrJournal=writes.filter(([,path])=>/\/(journal|trades|paper|orders|fills|chart-snapshots)(\/|$)/.test(path));
    assert.deepEqual(economicOrJournal,[['POST','/research/api/journal'],['POST','/research/api/journal']]);
    return {chain:chain.map(e=>({id:e.id,content:e.content,supersedes:e.supersedes??null,snapshot:e.snapshot_id})),
      reopened:capture.id,bookmark:capture.decision_replay,cutoff:capture.cutoff,pins:pass.pins,countsBefore,countsAfter,economicOrJournal};
  }finally{page.off('request',onRequest);}
}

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
    const pass=receipt.checks.find(item=>item.ref.view==='primary');
    assert.ok(pass);
    const inspectionWrites=writes.slice();
    const passRevisions=await revisePass(page,pass,fixture,countsAfter);
    return {passRevisions,controlled:'499 later equal-time Questions; one overwritten bookmark in a disposable copy',
      oldest:peer.journal.entry,peer:peer.ref,pins:peer.pins,cutoff:peer.cutoff,verifiedId:verified.id,
      change,shortcutStatus:denied.status(),detailStatus:detail.status(),countsBefore,countsAfter,writes:inspectionWrites};
  }finally{await browser.close();}
}
