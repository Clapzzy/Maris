import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {createInterface} from 'node:readline';
import {readFileSync, mkdirSync} from 'node:fs';
import {resolve} from 'node:path';
import {createRequire} from 'node:module';
const require=createRequire(import.meta.url);
const {chromium}=require(process.env.MARIS_PLAYWRIGHT||'playwright');
const [data,output,mode='fixture']=process.argv.slice(2);
mkdirSync(output,{recursive:true});
const browser=await chromium.launch({headless:true});
const bridge=spawn(process.env.MARIS_PYTHON||'python3',['tests/fixtures/web/bridge.py',data],{stdio:['pipe','pipe','inherit']});
const pending=new Map();let serial=0;
createInterface({input:bridge.stdout}).on('line',line=>{const reply=JSON.parse(line);pending.get(reply.id)?.(reply);pending.delete(reply.id);});
const request=path=>new Promise(ok=>{const id=serial++;pending.set(id,ok);bridge.stdin.write(JSON.stringify({id,path})+'\n');});
const errors=[];
try{
  const context=await browser.newContext({viewport:{width:1600,height:900},serviceWorkers:'block'});
  await context.route('**/*',async route=>{
    const url=new URL(route.request().url());assert.equal(url.origin,'http://maris.local',`External request: ${url}`);
    const reply=await request(url.pathname+url.search);
    await route.fulfill({status:reply.status,contentType:reply.contentType,body:Buffer.from(reply.body,'base64')});
  });
  const page=await context.newPage();
  page.on('pageerror',error=>errors.push(error.message));
  page.on('console',message=>{if(message.type()==='error')errors.push(message.text());});
  page.on('requestfailed',req=>errors.push(`${req.url()}: ${req.failure()?.errorText}`));
  const goto=async url=>{await page.goto(url);await page.waitForSelector('.vessel-card',{state:'attached'});await page.waitForFunction(()=>document.querySelector('#message').hidden);};
  const step=async n=>{await page.getByRole('button',{name:new RegExp(`^Step ${n}:`)}).click();assert.equal(await page.locator('#step-number').innerText(),`${n} / 7`);};
  const noOverflow=async()=>{
    assert.equal(await page.evaluate(()=>document.documentElement.scrollHeight>innerHeight),false,'Page scrolls vertically');
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,'Page scrolls horizontally');
    const rect=await page.locator('.workspace').boundingBox();assert.ok(rect.height>200);
    const footer=await page.locator('footer').boundingBox();assert.equal(footer.y+footer.height,900);
    for(const selector of ['#detail','#cards','#risk-panel']){
      if(await page.locator(selector).isVisible()){
        const r=await page.locator(selector).boundingBox();assert.ok(r.y+r.height<=footer.y+1,`${selector} exceeds footer`);
      }
    }
  };
  const stats=async expected=>assert.deepEqual(await page.locator('.stat strong').allTextContents(),expected.map(String));
  if(mode==='real'){
    const catalogue=JSON.parse(Buffer.from((await request('/api/scenes')).body,'base64'));
    for(const suffix of ['5C77','A1F4','0FF7']){
      const scene=catalogue.find(s=>s.scene_id.endsWith(suffix))?.scene_id;assert.ok(scene,`Missing ${suffix}`);
      const doc=JSON.parse(readFileSync(resolve(data,'runs',scene,'ships.json'),'utf8'));
      await goto(`http://maris.local/?scene=${scene}&step=1`);
      assert.equal(await page.locator('#scene-picker option').count(),catalogue.length);
      assert.match(await page.locator('#provenance').textContent(),new RegExp(scene));
      for(let n=1;n<=7;n++){
        assert.equal(await page.locator('#step-number').innerText(),`${n} / 7`);
        assert.equal(await page.locator('.vessel-card').count(),doc.ships.length);
        assert.equal(await page.locator('.ship-dot').count(),doc.ships.length);
        if(n===2)await stats([doc.counts.detections]);
        if(n===3){
          await stats(['matched','radar_only','ais_only','ais_mismatch','outside_radar'].map(k=>doc.counts[k]));
          assert.equal(await page.locator('.ais-icon').count(),doc.ais_positions.length);
          const extents=await page.evaluate(()=>[map.getBounds().toBBoxString(),aisMap.getBounds().toBBoxString()]);assert.equal(extents[0],extents[1]);
        }
        if(n>=4)await stats(['low','medium','high'].map(k=>doc.counts[k]));
        if(n===4)assert.equal(await page.locator('.distance-line').count(),doc.ships.filter(s=>s.nearest_infrastructure?.line).length);
        if(n===5)assert.equal(await page.locator('.distance-line').count(),doc.close_ship_pairs.length);
        if(n>=6){assert.equal(await page.locator('#detail').isVisible(),true);assert.doesNotMatch(await page.locator('#detail').innerText(),/of 10|configured threshold/);}
        if(n===7){assert.equal(await page.locator('#next').isVisible(),false);assert.equal(await page.getByText('pending review',{exact:true}).count(),3);}
        await page.waitForLoadState('networkidle');await noOverflow();
        await page.screenshot({path:resolve(output,`${suffix}-step-${n}.png`)});
        await page.setViewportSize({width:1440,height:900});await noOverflow();await page.setViewportSize({width:1600,height:900});
        if(n<7)await page.locator('#next').click();
      }
      await page.locator('.vessel-card').nth(1).click();
      const id=await page.locator('.vessel-card').nth(1).getAttribute('data-ship-id');assert.equal(new URL(page.url()).searchParams.get('ship'),id);
      await page.reload();await page.waitForSelector('.vessel-card');assert.equal(await page.locator('#step-number').innerText(),'7 / 7');
      assert.equal(await page.locator('.vessel-card[aria-pressed=true]').getAttribute('data-ship-id'),id);
      await page.locator('#start-over').click();assert.equal(await page.locator('#step-number').innerText(),'1 / 7');
      console.log(`${suffix}: ${doc.ships.length} cards; seven steps; counts, AIS, selection, deep links, 1600/1440×900 fit passed`);
    }
  }else if(mode==='edge'){
    await goto('http://maris.local/?scene=fixture-scene&step=99&ship=2');
    assert.equal(await page.locator('#step-number').innerText(),'7 / 7');
    assert.equal(await page.locator('.vessel-card[aria-pressed=true]').getAttribute('data-ship-id'),'real-matched');
    assert.match(await page.locator('.vessel-card').nth(1).innerText(),/not available near Test cable/);
    assert.equal(await page.locator('.vessel-card script').count(),0);assert.match(await page.locator('#detail').innerText(),/<script>/);
    await page.waitForFunction(()=>document.querySelector('.chip')?.naturalWidth===230);
    await page.locator('#back').click();assert.equal(await page.locator('#step-number').innerText(),'6 / 7');
    await page.goBack();assert.equal(await page.locator('#step-number').innerText(),'7 / 7');
    await page.goto('http://maris.local/?scene=empty&step=6');await page.waitForFunction(()=>document.querySelector('#message').textContent.includes('No vessel cards'));
    assert.equal(await page.locator('.vessel-card').count(),0);assert.match(await page.locator('#detail').innerText(),/not available/);
    await page.goto('http://maris.local/?scene=unavailable');await page.getByText('The requested scene is not available. Choose a cached scene above.').waitFor();
    await page.locator('#scene-picker').selectOption('fixture-scene');await page.waitForSelector('.vessel-card',{state:'attached'});await page.waitForFunction(()=>document.querySelector('#step-number').textContent==='1 / 7');
  }else{
    await goto('http://maris.local/?scene=fixture-scene&step=2');
    assert.equal(await page.locator('.vessel-card').count(),3);
    assert.deepEqual(await page.locator('.vessel-card').evaluateAll(cards=>cards.map(c=>c.dataset.shipId)),['example-high','real-matched','real-no-coverage']);
    await stats([2]);assert.match(await page.locator('[data-ship-id="real-matched"].vessel-card').innerText(),/Speed - 1.5 kn/);
    await step(1);await stats(['Sentinel-1C','04:21 UTC','25.0 %','12 km²']);assert.equal(await page.locator('#back').isVisible(),false);
    assert.match(await page.locator('#scene-time').innerText(),/28 Nov 2026 · 06:21 Sofia \/ 04:21 UTC/);
    assert.match(await page.locator('#scene-picker').innerText(),/Scene: Fixture port, 28 Nov/);
    await step(3);await stats([1,1,2,0,3]);assert.equal(await page.locator('.ais-icon').count(),2);assert.equal(await page.locator('.ais-arrow').count(),1);
    assert.equal(await page.locator('.ais-arrow').evaluate(el=>el.style.transform),'rotate(90deg)');
    assert.equal(await page.locator('#ais-panel .map-caption').innerText(),'AIS picture');
    await step(4);await stats([1,1,0]);assert.equal(await page.locator('.distance-line').count(),2);assert.match(await page.locator('.warning').innerText(),/High risk near cable Test cable/);
    assert.match(await page.locator('#route-note').textContent(),/Test cable/);
    await step(5);assert.equal(await page.locator('.distance-line').count(),1);assert.equal(await page.locator('#cards .group-title').first().innerText(),'Close contacts');
    assert.match(await page.locator('.vessel-card').first().innerText(),/No AIS - dark vessel/);
    await step(6);assert.match(await page.locator('#detail').innerText(),/8 points/i);assert.match(await page.locator('#detail').innerText(),/Why the rank is high/);
    await page.locator('[data-ship-id="real-matched"].vessel-card').click();assert.match(await page.locator('#detail').innerText(),/Waters: Fixture EEZ/);
    await step(7);await page.waitForFunction(()=>document.querySelector('.chip')?.naturalWidth===3);
    assert.equal(await page.getByText('pending review',{exact:true}).count(),3);assert.match(await page.locator('#detail').innerText(),/TEST VESSEL/);
    assert.match(await page.locator('#hazard-label').innerText(),/cable hazard zone \(≤ 2.0 km\)/);
    assert.equal(await page.locator('progress').getAttribute('max'),'12');assert.equal(await page.locator('progress').getAttribute('value'),'3');
    await page.locator('[data-ship-id="real-no-coverage"].ship-dot').dispatchEvent('click');assert.match(await page.locator('#detail').innerText(),/not available/);
    assert.equal(new URL(page.url()).searchParams.get('ship'),'real-no-coverage');await page.reload();await page.waitForSelector('.vessel-card');
    assert.equal(await page.locator('.vessel-card[aria-pressed=true]').getAttribute('data-ship-id'),'real-no-coverage');
    for(const width of [1600,1440]){
      await page.setViewportSize({width,height:900});
      for(let n=1;n<=7;n++){await step(n);await noOverflow();assert.equal(await page.locator('.vessel-card').count(),3);}
    }
    await page.screenshot({path:resolve(output,'fixture-detail.png')});
    await page.locator('#start-over').click();assert.equal(await page.locator('#step-number').innerText(),'1 / 7');
    if(mode==='cached'){assert.match(await page.locator('#basemap-credit').innerText(),/Fixture author/);assert.match(await page.locator('#basemap-note').textContent(),/2016/);await page.waitForFunction(()=>document.querySelectorAll('.leaflet-tile-loaded').length>0);}
    console.log('Fixture: seven stages, real-only counts, AIS courses, infrastructure/ship distances, risk reasons, review status, chips and viewport fit passed');
  }
  assert.deepEqual(errors,[]);
}finally{await browser.close();bridge.stdin.end();}
