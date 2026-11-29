import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {createInterface} from 'node:readline';
import {readFileSync, mkdirSync, writeFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {createRequire} from 'node:module';
import {createHash} from 'node:crypto';
const require=createRequire(import.meta.url);
const {chromium}=require(process.env.MARIS_PLAYWRIGHT||'/home/jorobg/Coding/Maris/node_modules/playwright');
const [data,output,mode='layout',origin='http://maris.local']=process.argv.slice(2);
assert.ok(['layout','interactions','ais-interactions','regression-card','regression-dot','regression-history','regression-race','regression-labels','regression-risk','regression-ais'].includes(mode),`Unknown QA mode: ${mode}`);
mkdirSync(output,{recursive:true});
const browser=await chromium.launch({headless:true});
const errors=[],results=[],inputs=[];
const fingerprint=raw=>createHash('sha256').update(raw).digest('hex');
const readScene=scene=>{
  const path=resolve(data,'runs',scene,'ships.json'),raw=readFileSync(path),doc=JSON.parse(raw);
  const input={scene_id:scene,ships:doc.ships.length,counts:doc.counts,sha256:fingerprint(raw)};
  inputs.push(input);return doc;
};
const inputChanges=()=>inputs.flatMap(input=>{const actual=fingerprint(readFileSync(resolve(data,'runs',input.scene_id,'ships.json')));return actual===input.sha256?[]:[{scene_id:input.scene_id,expected:input.sha256,actual}];});
let bridge;
try {
  const context=await browser.newContext({viewport:{width:1600,height:900},serviceWorkers:'block'});
  if(origin==='http://maris.local') {
    bridge=spawn(process.env.MARIS_PYTHON||'python3',['tests/fixtures/web/bridge.py',data],{stdio:['pipe','pipe','inherit']});
    const pending=new Map();let serial=0;
    createInterface({input:bridge.stdout}).on('line',line=>{const reply=JSON.parse(line);pending.get(reply.id)?.(reply);pending.delete(reply.id);});
    await context.route('**/*',async route=>{
      const url=new URL(route.request().url());assert.equal(url.origin,origin,`External request: ${url}`);
      const reply=await new Promise(ok=>{const id=serial++;pending.set(id,ok);bridge.stdin.write(JSON.stringify({id,path:url.pathname+url.search})+'\n');});
      await route.fulfill({status:reply.status,contentType:reply.contentType,body:Buffer.from(reply.body,'base64')});
    });
  } else {
    await context.route('**/*',route=>new URL(route.request().url()).origin===origin?route.continue():route.abort());
  }
  const page=await context.newPage();
  page.on('pageerror',error=>errors.push(error.message));
  page.on('console',message=>{if(message.type()==='error')errors.push(message.text());});
  page.on('requestfailed',req=>errors.push(`${req.url()}: ${req.failure()?.errorText}`));
  page.on('response',reply=>{if(reply.status()>=400)errors.push(`HTTP ${reply.status()}: ${reply.url()}`);});
  // The bridge routes browser requests only, so read the public catalogue in-page.
  await page.goto(origin);
  await page.waitForFunction(()=>document.querySelector('#message').hidden);
  await page.evaluate(()=>document.fonts.ready);
  const scenes=await page.evaluate(()=>fetch('/api/scenes').then(r=>r.json()));
  const sizes=[[1920,1080],[1600,900],[1536,864],[1440,900],[1366,768],[1280,720]];
  const goStep=async n=>{
    await page.getByRole('button',{name:new RegExp(`^Step ${n}:`)}).click();
    await page.waitForFunction(n=>document.querySelector('#step-number').textContent===`${n} / 7`,n);
  };
  const load=async(scene,step=1,ship='')=>{
    await page.goto(`${origin}/?${new URLSearchParams({scene,step,ship})}`);
    await page.waitForFunction(()=>document.querySelector('#message').hidden);
    await page.evaluate(()=>document.fonts.ready);
  };
  const inspect=async()=>page.evaluate(()=>{
    const failures=[];
    const box=e=>e.getBoundingClientRect();
    const intersects=(a,b)=>a.left<b.right-.5&&a.right>b.left+.5&&a.top<b.bottom-.5&&a.bottom>b.top+.5;
    const inside=(a,b)=>a.left>=b.left-1&&a.right<=b.right+1&&a.top>=b.top-1&&a.bottom<=b.bottom+1;
    if(document.documentElement.scrollHeight>innerHeight||document.documentElement.scrollWidth>innerWidth)failures.push('page scroll');
    const footer=box(document.querySelector('footer'));
    for(const selector of ['.workspace','#detail','#cards','#risk-panel']){
      const e=document.querySelector(selector),r=box(e);
      if(e.checkVisibility()&&r.bottom>footer.top+1)failures.push(`${selector} exceeds footer`);
    }
    const labels=[...document.querySelectorAll('.distance-label,.port-label')].filter(e=>e.checkVisibility()&&Number(getComputedStyle(e).opacity)>0);
    const visible=[];
    for(const e of labels){
      const r=box(e),bounds=box(e.closest('.leaflet-container'));
      if(intersects(r,bounds)){
        if(!inside(r,bounds))failures.push(`label outside map: ${e.textContent}`);
        visible.push(e);
      }
    }
    const km=visible.filter(e=>e.classList.contains('distance-label'));
    for(let i=0;i<km.length;i++)for(let j=i+1;j<km.length;j++)if(intersects(box(km[i]),box(km[j])))failures.push(`km labels overlap: ${km[i].textContent}/${km[j].textContent}`);
    // Cards/detail deliberately scroll. Text must fit horizontally even there.
    const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
    while(walker.nextNode()){
      const text=walker.currentNode,e=text.parentElement;
      if(!text.textContent.trim()||!e.checkVisibility()||e.closest('.leaflet-container,select,script,style'))continue;
      const range=document.createRange();range.selectNodeContents(text);
      for(const r of range.getClientRects()){
        for(let p=e;p&&p!==document.body;p=p.parentElement){
          const style=getComputedStyle(p),b=box(p);
          if(['hidden','auto','scroll'].includes(style.overflowX)&&(r.left<b.left-2||r.right>b.right+2))failures.push(`clipped text: ${text.textContent.trim()}`);
          if(style.overflowY==='hidden'&&(r.top<b.top-2||r.bottom>b.bottom+2))failures.push(`clipped text: ${text.textContent.trim()}`);
        }
      }
    }
    const text=document.body.innerText;
    if(/undefined|NaN|\d{4}-\d\d-\d\dT|Burgas Bay|7\/10|Katrina|Balchik|\bActive\b/.test(text))failures.push('invalid/mock/raw date text');
    const description=box(document.querySelector('#step-description')),band=box(document.querySelector('.walkthrough'));
    if(description.bottom>band.bottom-3)failures.push('description exceeds walkthrough band');
    return [...new Set(failures)];
  });
  if(mode.startsWith('regression-')) {
    const first=scenes[0].scene_id;
    await load(first,2,'real-matched');
    if(mode==='regression-card'||mode==='regression-dot'){
      const selector=mode==='regression-card'?'.vessel-card':'.ship-dot';
      const target=page.locator(`${selector}[data-ship-id="real-matched"]`);
      await target.focus();await page.keyboard.press('Enter');
      assert.equal(await target.evaluate(e=>e===document.activeElement),true,`${selector}: Enter must preserve focus after redraw`);
      await page.keyboard.press('Space');
      assert.equal(await target.evaluate(e=>e===document.activeElement),true,`${selector}: Space must preserve focus after redraw`);
      assert.equal(await page.locator('.vessel-card[aria-pressed=true]').getAttribute('data-ship-id'),'real-matched');
      if(selector==='.vessel-card'){
        await page.keyboard.press('Tab');
        assert.equal(await page.locator('.vessel-card[data-ship-id="real-no-coverage"]').evaluate(e=>e===document.activeElement),true,'Tab continues to next card');
      }
    } else if(mode==='regression-ais'){
      await page.locator('.vessel-card[data-ship-id="example-high"]').click();
      await goStep(3);
      const matched=page.locator('.ais-icon').first();
      await matched.focus();await page.keyboard.press('Enter');
      assert.equal(await page.locator('.vessel-card[aria-pressed=true]').getAttribute('data-ship-id'),'real-matched','AIS Enter must select the matching radar vessel');
      assert.equal(await matched.evaluate(e=>e===document.activeElement),true,'AIS Enter selection must retain focus after redraw');
      await page.keyboard.press('Space');
      assert.equal(await matched.evaluate(e=>e===document.activeElement),true,'AIS Space selection must retain focus after redraw');
      await page.locator('.ais-icon').nth(1).click();
      assert.equal(await page.locator('.vessel-card[aria-pressed=true]').getAttribute('data-ship-id'),'real-matched','Unmatched AIS has no radar vessel to select');
      await goStep(4);
      assert.equal(await page.locator('.vessel-card[aria-pressed=true]').getAttribute('data-ship-id'),'real-matched');
    } else if(mode==='regression-risk'){
      const fills=[];
      for(const step of [6,7]){
        await goStep(step);
        for(const [id,risk] of [['real-no-coverage','low'],['real-matched','medium'],['example-high','high']]){
          await page.locator(`.vessel-card[data-ship-id="${id}"]`).click();
          const palette=await page.evaluate(()=>{
            const card=document.querySelector('.vessel-card[aria-pressed=true]');
            return {strip:getComputedStyle(document.querySelector('.risk-strip')).backgroundColor,
              badge:getComputedStyle(card.querySelector('.risk-badge')).backgroundColor,
              headline:getComputedStyle(document.querySelector('.headline')).borderLeftColor,
              card:getComputedStyle(card).borderLeftColor,
              progress:document.querySelector('progress')?getComputedStyle(document.querySelector('progress')).accentColor:null};
          });
          await page.screenshot({path:resolve(output,`risk-${risk}-step-${step}.png`)});
          assert.equal(palette.strip,palette.badge,`${risk}: detail fill must agree with risk badge`);
          assert.equal(palette.headline,palette.card,`${risk}: headline border must agree with card border`);
          if(step===7)assert.equal(palette.progress,palette.card,`${risk}: progress must agree with selected risk`);
          fills.push(palette.strip);
        }
      }
      assert.equal(new Set(fills).size,3,'Low, medium and high need distinct risk colors');
    } else if(mode==='regression-labels'){
      const fixture=JSON.parse(readFileSync(new URL('./label-edges.json',import.meta.url),'utf8'));
      await goStep(4);
      for(const [width,height] of fixture.viewports){
        await page.setViewportSize({width,height});await page.waitForTimeout(250);
        await page.evaluate(cases=>{
          distanceLayer.clearLayers();
          for(const [index,item] of cases.entries())addDistance(item.points.map(p=>map.containerPointToLatLng(p)),item.text,index);
          placeDistanceLabels();
        },fixture.labels);
        const visibility=await page.locator('.distance-label').evaluateAll(labels=>labels.map(e=>Number(getComputedStyle(e).opacity)>0));
        for(const [index,item] of fixture.labels.entries())if(item.visible!==undefined)assert.equal(visibility[index],item.visible,`${width}: ${item.text}`);
        assert.deepEqual(await inspect(),[],`${width}: measured label bounds`);
      }
      // Verify the same layers after resizing without recreating them.
      await page.setViewportSize({width:1280,height:720});await page.waitForTimeout(250);
      assert.deepEqual(await inspect(),[],'Existing labels must be repositioned after resize');
      await page.screenshot({path:resolve(output,'label-edges.png')});
    } else if(mode==='regression-history'||mode==='regression-race'){
      await load(first,4,'real-no-coverage');
      const second=scenes[1].scene_id;
      await page.locator('#scene-picker').selectOption(second);
      await page.waitForFunction(scene=>document.querySelector('#message').hidden&&new URL(location.href).searchParams.get('scene')===scene,second);
      if(mode==='regression-race'){
        await page.route(`**/data/runs/${first}/ships.json`,async route=>{
          await new Promise(ok=>setTimeout(ok,350));await route.fallback();
        });
        await page.goBack();
        await page.waitForFunction(()=>!document.querySelector('#message').hidden&&document.querySelector('#message').textContent.includes('Loading'));
        await page.goForward();await page.waitForTimeout(550);
        await page.screenshot({path:resolve(output,'history-race.png')});
        assert.equal(new URL(page.url()).searchParams.get('scene'),second);
        assert.equal(await page.locator('#scene-picker').inputValue(),second,'Late Back response must not replace the scene after Forward');
        assert.equal(await page.locator('#message').isVisible(),false,'Canceled scene load must clear loading status');
        assert.equal(await page.evaluate(()=>state.scene),second);
        assert.equal(await page.locator('#step-number').innerText(),'1 / 7');
      } else {
      await page.goBack();
      await page.waitForFunction(scene=>document.querySelector('#scene-picker').value===scene,first);
      assert.equal(new URL(page.url()).searchParams.get('scene'),first);
      assert.equal(await page.locator('#step-number').innerText(),'4 / 7','Back restores the walkthrough before scene switch');
      assert.equal(await page.locator('.vessel-card[aria-pressed=true]').getAttribute('data-ship-id'),'real-no-coverage');
      await page.goForward();
      await page.waitForFunction(scene=>document.querySelector('#scene-picker').value===scene,second);
      assert.equal(await page.locator('#step-number').innerText(),'1 / 7');
      }
    }
    assert.deepEqual(errors,[]);console.log(`${mode}: passed`);
  } else if(mode==='ais-interactions') {
    const counters={pointer:0,keyboard:0,selectionAcrossSteps:0,crowdedZoom:0};
    for(const scene of scenes){
      const doc=readScene(scene.scene_id);
      await load(scene.scene_id,3);
      assert.equal(await page.locator('.ais-icon').count(),(doc.ais_positions||[]).length);
      for(const [index,position] of (doc.ais_positions||[]).entries()){
        await page.evaluate(({lat,lon})=>aisMap.setView([lat,lon],13,{animate:false}),position);
        const prior=await page.locator('.vessel-card[aria-pressed=true]').getAttribute('data-ship-id');
        const ship=doc.ships.find(s=>s.ais_status==='matched'&&String(s.ais?.mmsi)===String(position.mmsi));
        const expected=ship?.id||prior,marker=page.locator('.ais-icon').nth(index);
        try{await marker.click({timeout:1000});}catch(error){
          if(!error.message.includes('intercepts pointer events'))throw error;
          await page.evaluate(({lat,lon})=>aisMap.setView([lat,lon],18,{animate:false}),position);
          await marker.click({timeout:3000});counters.crowdedZoom++;
        }
        counters.pointer++;
        assert.equal(await page.locator('.vessel-card[aria-pressed=true]').getAttribute('data-ship-id'),expected);
        await marker.focus();await page.keyboard.press('Enter');counters.keyboard++;
        assert.equal(await marker.evaluate(e=>e===document.activeElement),true,'AIS keyboard focus');
        assert.equal(await page.locator('.vessel-card[aria-pressed=true]').getAttribute('data-ship-id'),expected);
        assert.equal(await page.locator(`.ship-dot[data-ship-id="${expected}"]`).getAttribute('stroke'),'white');
        assert.equal(new URL(page.url()).searchParams.get('ship'),expected);
        await goStep(4);assert.equal(await page.locator('.vessel-card[aria-pressed=true]').getAttribute('data-ship-id'),expected);
        await goStep(3);counters.selectionAcrossSteps++;
      }
      await page.screenshot({path:resolve(output,`${scene.scene_id.slice(-4)}-ais.png`)});
    }
    const changedInputs=inputChanges();
    writeFileSync(resolve(output,'ais-interactions.json'),JSON.stringify({counters,errors,inputs,changedInputs},null,2)+'\n');
    console.log(JSON.stringify({counters,errors,changedInputs}));
    assert.deepEqual(changedInputs,[]);assert.deepEqual(errors,[]);
  } else if(mode==='interactions') {
    const failures=[], counters={cards:0,dots:0,keyboard:0,navigation:0,zoom:0,resize:0,history:0};
    const check=(condition,message)=>{if(!condition)failures.push(message);};
    const selectedId=()=>page.locator('.vessel-card[aria-pressed=true]').getAttribute('data-ship-id');
    const checkSelection=async(id,source)=>{
      check(await selectedId()===id,`${source} card state ${id}`);
      check(await page.locator(`.ship-dot[data-ship-id="${id}"]`).getAttribute('stroke')==='white',`${source} marker state ${id}`);
      check(new URL(page.url()).searchParams.get('ship')===id,`${source} URL state ${id}`);
    };
    for(const scene of scenes){
      const doc=readScene(scene.scene_id);
      await load(scene.scene_id,2);
      const ordered=await page.locator('.vessel-card').evaluateAll(es=>es.map(e=>e.dataset.shipId));
      // Tab from the scene picker reaches the step buttons; Enter activates them.
      await page.locator('#scene-picker').focus();await page.keyboard.press('Tab');
      check(await page.locator('.step-dot').first().evaluate(e=>e===document.activeElement),'Tab does not reach step 1');
      await page.keyboard.press('Enter');check(await page.locator('#step-number').innerText()==='1 / 7','Enter does not activate step');counters.keyboard++;
      for(let step=1;step<=7;step++){
        await goStep(step);
        if([2,4,5,6,7].includes(step))for(const id of ordered){
          await page.locator(`.vessel-card[data-ship-id="${id}"]`).click();
          await checkSelection(id,`card step ${step}`);counters.cards++;
          if(step>=6)check((await page.locator('#detail h2').textContent()).includes(`Vessel - ${doc.ships.find(s=>s.id===id).display_number} ·`),`detail selection ${id}`);
        }
        // Each actual marker receives a pointer click. Zoom 13 separates close returns.
        for(const ship of doc.ships){
          await page.evaluate(({lat,lon})=>{map.setView([lat,lon],13,{animate:false});},ship);
          const dot=page.locator(`.ship-dot[data-ship-id="${ship.id}"]`);
          try{await dot.click({timeout:2500});}catch(error){failures.push(`unclickable dot ${scene.scene_id.slice(-4)}/${step}/${ship.id}: ${error.message.split('\n')[0]}`);continue;}
          await checkSelection(ship.id,`dot step ${step}`);counters.dots++;
        }
        console.log(`${scene.scene_id.slice(-4)} step ${step}: cards/dots checked`);
        // Step navigation must retain the selected vessel.
        const id=await selectedId();
        if(step<7){await page.locator('#next').click();await checkSelection(id,'Next');await page.locator('#back').click();await checkSelection(id,'Back');counters.navigation+=2;}
        await page.setViewportSize({width:1280,height:720});await page.waitForTimeout(220);
        check(await selectedId()===id,'Resize loses selection');
        if(step===3){
          const extents=await page.evaluate(()=>[map.getBounds().toBBoxString(),aisMap.getBounds().toBBoxString()]);
          check(extents[0]===extents[1],'Resize desynchronizes AIS map');
        }
        const issues=await inspect();failures.push(...issues.map(x=>`${scene.scene_id.slice(-4)} step ${step} resized: ${x}`));counters.resize++;
        await page.setViewportSize({width:1600,height:900});
        await page.evaluate(()=>{map.setZoom(12,{animate:false});});
        await page.locator('#map .leaflet-control-zoom-in').click();
        check(await page.evaluate(()=>map.getZoom())===13,'Zoom + cannot reach 13');
        await page.locator('#map .leaflet-control-zoom-out').click();
        check(await page.evaluate(()=>map.getZoom())===12,'Zoom - fails');counters.zoom+=2;
      }
      await goStep(2);
      await page.locator('#map').focus();
      const beforePan=await page.evaluate(()=>map.getCenter().lng);
      await page.keyboard.press('ArrowRight');
      await page.waitForTimeout(300);
      check(await page.evaluate(()=>map.getCenter().lng)>beforePan,'Map keyboard ArrowRight does not pan');counters.keyboard++;
      const card=page.locator(`.vessel-card[data-ship-id="${ordered[0]}"]`);
      await card.focus();await page.keyboard.press('Enter');
      check(await card.evaluate(e=>e===document.activeElement),'Keyboard card activation drops focus');counters.keyboard++;
      await page.screenshot({path:resolve(output,`${scene.scene_id.slice(-4)}-keyboard-card.png`)});
      const dot=page.locator(`.ship-dot[data-ship-id="${ordered[0]}"]`);
      await dot.focus();await page.keyboard.press('Enter');
      check(await dot.evaluate(e=>e===document.activeElement),'Keyboard dot activation drops focus');counters.keyboard++;
      await page.screenshot({path:resolve(output,`${scene.scene_id.slice(-4)}-keyboard-dot.png`)});
      await goStep(6);await page.locator('#back').click();
      await page.goBack();check(await page.locator('#step-number').innerText()==='6 / 7','Browser Back fails step deep link');
      await page.goForward();check(await page.locator('#step-number').innerText()==='5 / 7','Browser Forward fails step deep link');counters.history+=2;
      await goStep(7);await page.locator('#start-over').click();
      check(await page.locator('#step-number').innerText()==='1 / 7','Start over fails');counters.navigation++;
      console.log(`${scene.scene_id.slice(-4)}: selection/navigation checked`);
    }
    if(scenes.length>1){
      const [a,b]=scenes;
      await load(a.scene_id,4);
      const id=await selectedId();
      await page.locator('#scene-picker').selectOption(b.scene_id);
      await page.waitForFunction(scene=>document.querySelector('#message').hidden&&new URL(location.href).searchParams.get('scene')===scene,b.scene_id);
      check(await page.locator('#step-number').innerText()==='1 / 7','Scene switch should restart walkthrough');
      await page.goBack();await page.waitForTimeout(200);
      check(new URL(page.url()).searchParams.get('scene')===a.scene_id&&await page.locator('#step-number').innerText()==='4 / 7'&&await selectedId()===id,'Scene switch destroys previous deep link');
      await page.goForward();await page.waitForTimeout(200);
      check(new URL(page.url()).searchParams.get('scene')===b.scene_id,'Browser Forward loses scene');counters.history+=2;
    }
    const changedInputs=inputChanges();
    writeFileSync(resolve(output,'interactions.json'),JSON.stringify({counters,failures,errors,inputs,changedInputs},null,2)+'\n');
    console.log(JSON.stringify({counters,failures,errors,inputs,changedInputs},null,2));
    assert.deepEqual(changedInputs,[],'Inputs changed during QA');assert.deepEqual(errors,[]);assert.deepEqual(failures,[]);
  } else for(const scene of scenes){
    const doc=readScene(scene.scene_id);
    const suffix=scene.scene_id.slice(-4);
    await load(scene.scene_id);
    for(const [width,height] of sizes){
      await page.setViewportSize({width,height});
      for(let step=1;step<=7;step++){
        await goStep(step);
        await page.waitForTimeout(30);
        const failures=await inspect();
        assert.deepEqual((await page.locator('.vessel-card').evaluateAll(es=>es.map(e=>e.dataset.shipId))).sort(),doc.ships.map(s=>s.id).sort());
        assert.equal(await page.locator('.ship-dot').count(),doc.ships.filter(s=>Number.isFinite(s.lat)&&Number.isFinite(s.lon)).length);
        if(step===1){
          const expected=[doc.scene.satellite,`${new Date(doc.acquisition_time).toISOString().slice(11,16)} UTC`];
          if(Number.isFinite(doc.scene_coverage_fraction))expected.push(`${(100*doc.scene_coverage_fraction).toFixed(1)} %`);
          expected.push(Number.isFinite(doc.scene.sea_area_km2)?`${Math.round(doc.scene.sea_area_km2).toLocaleString('en-GB')} km²`:'not available');
          assert.deepEqual(await page.locator('.stat strong').allTextContents(),expected);
        } else {
          const keys=step===2?['detections']:step===3?['matched','radar_only','ais_only','ais_mismatch','outside_radar']:['low','medium','high'];
          assert.deepEqual(await page.locator('.stat strong').allTextContents(),keys.map(k=>String(doc.counts[k])));
        }
        results.push({scene:suffix,width,height,step,failures});
        if(width===1600||(width===1280&&[5,6,7].includes(step))){
          await page.screenshot({path:resolve(output,`${suffix}-${width}-step-${step}.png`)});
        }
      }
    }
    console.log(`${suffix}: ${sizes.length*7} layouts checked`);
  }
  if(mode==='layout'){
  const changedInputs=inputChanges();
  writeFileSync(resolve(output,'layout.json'),JSON.stringify({results,errors,inputs,changedInputs},null,2)+'\n');
  const failed=results.filter(r=>r.failures.length);
  console.log(JSON.stringify({cases:results.length,failed:failed.length,errors,examples:failed.slice(0,12)},null,2));
  assert.deepEqual(errors,[]);
  assert.deepEqual(changedInputs,[],'Inputs changed during QA');
  assert.equal(failed.length,0,`${failed.length} layout cases failed; see layout.json`);
  }
} finally {await browser.close();bridge?.stdin.end();}
