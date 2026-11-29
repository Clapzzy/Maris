'use strict';
const steps = [
  ['The radar scene', 'A Copernicus radar pass gives a dated view of the Black Sea, even through cloud and darkness.'],
  ['Radar detections', 'Each marked radar return is a vessel candidate that can be checked against the original image.'],
  ['Compare with AIS', 'Comparing radar with received AIS separates matched vessels from candidates with no matching broadcast.'],
  ['Infrastructure and risk', 'Proximity to cables and pipelines helps the analyst decide which vessel needs attention first.'],
  ['Ship-to-ship transfer risk', 'Vessels close together, dark contacts and slow drift can indicate ship-to-ship transfers. Distances are measured on the radar image.'],
  ['Draft for review', 'The evidence becomes a draft for human review, with the radar chip and reasons kept alongside it.'],
  ['Alerting', 'Review vessel identification and risk evidence before sending a draft to the responsible authorities.'],
];
const $ = id => document.getElementById(id);
const unavailable = 'not available';
const number = value => typeof value === 'number' && Number.isFinite(value);
const present = value => value !== null && value !== undefined && value !== '';
const valueText = value => present(value) ? String(value) : unavailable;
const fixed = (value, digits, unit = '') => number(value) ? `${value.toFixed(digits)}${unit}` : unavailable;
const distanceText = near => fixed(number(near?.distance_m) ? near.distance_m / 1000 : null, 1, ' km');
const lengthText = value => number(value) ? `${Math.round(value)} m` : unavailable;
const pointsText = value => number(value) ? `${value} ${value === 1 ? 'point' : 'points'}` : unavailable;
const color = key => getComputedStyle(document.documentElement).getPropertyValue(`--${key}`).trim();
const node = (tag, text, className) => {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = valueText(text);
  if (className) element.className = className;
  return element;
};
const state = {scene:null, step:1, ship:null, document:null, ships:[], labels:{}, generation:0, basemap:null, land:null};
const map = L.map('map', {attributionControl:true, fadeAnimation:false, zoomAnimation:false, zoomSnap:.1}).setView([43.3,33.5], 5);
const aisMap = L.map('ais-map', {attributionControl:false, fadeAnimation:false, zoomAnimation:false, zoomSnap:.1}).setView([43.3,33.5], 5);
map.attributionControl.setPrefix(false);
L.control.scale({imperial:false}).addTo(map);
map.createPane('fallback-land').style.zIndex = 190;
map.createPane('hazard-zone').style.zIndex = 350;
const landLayer = L.featureGroup().addTo(map);
const footprintLayer = L.featureGroup().addTo(map);
const routeLayer = L.featureGroup().addTo(map);
const distanceLayer = L.featureGroup().addTo(map);
const hazardLayer = L.featureGroup().addTo(map);
const portLayer = L.featureGroup().addTo(map);
const shipLayer = L.featureGroup().addTo(map);
const aisLayer = L.featureGroup().addTo(aisMap);
let syncing = false;
for (const [source,target] of [[map,aisMap],[aisMap,map]]) source.on('moveend', () => {
  if (state.step !== 3 || syncing) return;
  syncing = true; target.setView(source.getCenter(),source.getZoom(),{animate:false}); syncing = false;
});
map.on('zoomend', () => {
  const ship = selected();
  if (state.step === 7 && ship) renderHazard(ship);
});
const selected = () => state.ships.find(s => s.id === state.ship);
const closeContact = ship => number(ship.nearest_ship?.distance_m) && number(state.document.viewmodel?.nearest_ship_distance_m) && ship.nearest_ship.distance_m <= state.document.viewmodel.nearest_ship_distance_m;

function seenText(iso){const d=new Date(iso);if(isNaN(d))return null;return d.toLocaleString('en-GB',{timeZone:'UTC',day:'numeric',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit'})+' UTC';}
async function read(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`Could not read cached file (${response.status}): ${url}`);
  return response.json();
}
function parseLocation() {
  const query = new URLSearchParams(location.search), step = Number(query.get('step') || 1);
  return {scene:query.get('scene'),step:Number.isInteger(step)?Math.max(1,Math.min(7,step)):1,ship:query.get('ship')};
}
function writeLocation(replace = false) {
  const query = new URLSearchParams({scene:state.scene,step:state.step});
  if (state.ship) query.set('ship',state.ship);
  history[replace?'replaceState':'pushState']({},'',`?${query}`);
}
function dateParts(value, zone = 'UTC') {
  const date = new Date(value);
  if (!present(value) || Number.isNaN(date.getTime())) return {date:unavailable,time:unavailable};
  return {date:new Intl.DateTimeFormat('en-GB',{timeZone:zone,day:'numeric',month:'short',year:'numeric'}).format(date),
    time:new Intl.DateTimeFormat('en-GB',{timeZone:zone,hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(date)};
}
function sceneLabel(document) {
  const date = dateParts(document.acquisition_time).date.replace(/ \d{4}$/, '');
  return `Scene: ${valueText(document.scene_nearest_port)}, ${date}`;
}
function aisText(ship) {
  if (ship.ais_status === 'matched') return `Speed - ${fixed(ship.ais?.speed_knots,1,' kn')}`;
  return ship.ais_status === 'no_ais_coverage' ? 'No AIS coverage' : 'No AIS broadcast';
}
function nearestText(ship) {
  const near = ship.nearest_infrastructure;
  return near ? `${distanceText(near)} near ${valueText(near.name)}` : unavailable;
}
function renderStats() {
  const doc = state.document, counts = doc.counts || {};
  let values;
  if (state.step === 1) {
    values = [['satellite',doc.scene?.satellite],['acquisition time',`${dateParts(doc.acquisition_time).time} UTC`]];
    if (number(doc.scene_coverage_fraction)) values.push(['of the scene in our area',`${(doc.scene_coverage_fraction*100).toFixed(1)} %`]);
    values.push(['open sea analysed',number(doc.scene?.sea_area_km2)?`${Math.round(doc.scene.sea_area_km2).toLocaleString('en-GB')} km²`:unavailable]);
  } else if (state.step === 2) values = [['radar detections',counts.detections]];
  else if (state.step === 3) values = [['matched to AIS',counts.matched],['radar only (no AIS)',counts.radar_only],['AIS without echo',counts.ais_only],['AIS mismatch',counts.ais_mismatch],['outside radar view',counts.outside_radar]];
  else values = ['low','medium','high'].map(level => [level,counts[level]]);
  $('stats').replaceChildren(...values.map(([label,value]) => {
    const item = node('div',undefined,'stat'); item.append(node('strong',valueText(value)),node('span',label)); return item;
  }));
}
function warningFor(ship) {
  return ship.risk_level === 'high' && number(ship.nearest_infrastructure?.distance_m) &&
    number(state.document.viewmodel?.infrastructure_near_m) && ship.nearest_infrastructure.distance_m <= state.document.viewmodel.infrastructure_near_m;
}
function cardFor(ship) {
  const card = node('button',undefined,'vessel-card'); card.type='button';
  card.dataset.shipId=ship.id; card.dataset.risk=ship.risk_level; card.setAttribute('aria-pressed',String(ship.id===state.ship));
  const heading=node('span',undefined,'card-heading'); heading.append(node('strong',`Detected Vessel - ${valueText(ship.display_number)}`),node('span',`${valueText(ship.risk_level)} risk`,'risk-badge'));
  let lines;
  if (state.step===5) {
    const identity=ship.ais_status==='matched'?`Matched AIS - ${valueText(ship.ais?.name)}`:
      ship.ais_status==='no_ais_coverage'?'No AIS coverage':ship.ais_status==='dark'?'No AIS - dark vessel':'No matching AIS broadcast';
    lines=[identity,ship.nearest_ship?`${distanceText(ship.nearest_ship)} from V${valueText(ship.nearest_ship.display_number)}`:'Nearest vessel not available'];
  } else lines=[nearestText(ship),aisText(ship)];
  card.append(heading,...lines.map(text=>node('p',text)));
  card.addEventListener('click',()=>selectShip(ship.id)); return card;
}
function renderCards() {
  $('cards').replaceChildren(); $('card-count').textContent=String(state.ships.length);
  $('list-title').textContent='';
  let groups=[['',state.ships]];
  if (state.step===4) groups=[['Dangerous distance',state.ships.filter(s=>s.risk_level!=='low')],['Safe distance',state.ships.filter(s=>s.risk_level==='low')]];
  if (state.step===5) groups=[['Close contacts',state.ships.filter(closeContact).sort((a,b)=>Number(a.ais_status==='matched')-Number(b.ais_status==='matched'))],['Other vessels',state.ships.filter(s=>!closeContact(s))]];
  for(const [title,ships] of groups){
    if(title) $('cards').append(node('h2',title,'group-title'));
    if(state.step===4 && title==='Dangerous distance'){
      const ship=ships.find(warningFor);
      if(ship){const near=ship.nearest_infrastructure, warning=node('p',undefined,'warning'),icon=node('img');icon.src='/triangle-alert.svg';icon.alt='Warning';warning.append(icon,node('span',`High risk near ${near.kind} ${near.name}`));$('cards').append(warning);}
    }
    for(const ship of ships) $('cards').append(cardFor(ship));
    if(title && !ships.length) $('cards').append(node('p','None in this scene','muted'));
  }
}
function renderLand() {
  landLayer.clearLayers();
  if(state.land) L.geoJSON(state.land.collection,{pane:'fallback-land',interactive:false,style:{fillColor:'#eee',color:'#b3b3b3',weight:.7,fillOpacity:1}}).addTo(landLayer);
  $('basemap-note').textContent=state.basemap?`Cached basemap · imagery from ${valueText(state.basemap.acquisition_year)}`:state.land?`Plain offline map · ${state.land.attribution}`:'Plain offline map · no cached imagery or coastline available.';
}
function renderPorts(target,plain=false){
  for(const port of state.document.ports || []){
    if(!number(port.lat)||!number(port.lon))continue;
    L.circleMarker([port.lat,port.lon],{radius:2,color:plain?'#545454':'white',weight:1,fillOpacity:1,interactive:false})
      .bindTooltip(node('span',port.name),{permanent:true,direction:'right',className:'port-label',offset:[4,0]}).addTo(target);
  }
}
function renderRoutes(target){
  for(const route of state.document.context_lines || []){
    if(!route.geometry)continue;
    const layer=L.geoJSON(route.geometry,{style:{color:color(route.kind==='cable'?'cable':'pipeline'),weight:3,dashArray:route.kind==='cable'?'12 8':undefined}}).addTo(target);
    layer.bindTooltip(node('span',`${valueText(route.name)}${route.placeholder||route.approximate?' (schematic)':''}`));
  }
}
function addDistance(points,text,index,showLabel=true){
  const line=L.polyline(points,{color:'white',weight:2,className:'distance-line',interactive:false}).addTo(distanceLayer);
  if(showLabel){
    const fraction=.25+(index%4)*.15;
    const start=map.project(points[0]),end=map.project(points[1]);
    const at=map.unproject(start.multiplyBy(1-fraction).add(end.multiplyBy(fraction)));
    const tooltip=L.tooltip({permanent:true,direction:'center',className:'distance-label',offset:[0,0]})
      .setLatLng(at).setContent(node('span',text)).addTo(distanceLayer);
    tooltip._displayIndex=index;
    tooltip._distancePoints=points;
  }
  return line;
}
function placePortLabels(target){
  const bounds=target.getContainer().getBoundingClientRect();
  for(const label of target.getContainer().querySelectorAll('.port-label')){
    const rect=label.getBoundingClientRect();
    label.style.opacity=rect.left>=bounds.left+2&&rect.right<=bounds.right-2&&rect.top>=bounds.top+2&&rect.bottom<=bounds.bottom-2?'1':'0';
  }
}
function placeDistanceLabels(){
  placePortLabels(map);
  const bounds=map.getContainer().getBoundingClientRect();
  const localRect=element=>{const r=element.getBoundingClientRect();return {left:r.left-bounds.left,right:r.right-bounds.left,top:r.top-bounds.top,bottom:r.bottom-bounds.top};};
  const placed=[...map.getContainer().parentElement.querySelectorAll('.port-label,.leaflet-control,.legend,#hazard-label')]
    .filter(element=>element.checkVisibility()&&getComputedStyle(element).opacity!=='0').map(localRect);
  const size=map.getSize();
  distanceLayer.eachLayer(layer=>{
    if(!layer._distancePoints)return;
    const element=layer.getElement();if(!element)return;
    const {width,height}=element.getBoundingClientRect();
    const [start,end]=layer._distancePoints.map(point=>map.latLngToContainerPoint(point));
    let chosen,rectangle;
    for(const fraction of [.5,.3,.7,.15,.85]){
      for(const offset of [-14,20,-46,52]){
        const point=start.multiplyBy(1-fraction).add(end.multiplyBy(fraction)).add([0,offset]);
        const rect={left:point.x-width/2,right:point.x+width/2,top:point.y-height/2,bottom:point.y+height/2};
        if(rect.left>=8&&rect.right<=size.x-8&&rect.top>=8&&rect.bottom<=size.y-8&&
           placed.every(other=>rect.right+6<other.left||rect.left-6>other.right||rect.bottom+6<other.top||rect.top-6>other.bottom)){
          chosen=point;rectangle=rect;break;
        }
      }
      if(chosen)break;
    }
    if(chosen){layer.setLatLng(map.containerPointToLatLng(chosen));layer.setOpacity(1);placed.push(rectangle);}
    else layer.setOpacity(0);
  });
}
map.on('moveend resize',placeDistanceLabels);
aisMap.on('moveend resize',()=>placePortLabels(aisMap));
function renderHazard(ship){
  hazardLayer.clearLayers();$('hazard-label').hidden=true;
  const near=ship.nearest_infrastructure, metres=state.document.viewmodel?.infrastructure_near_m;
  if(state.step!==7||!near||!number(metres))return;
  const route=(state.document.context_lines || []).find(r=>r.name===near.name&&r.kind===near.kind);
  if(!route?.geometry)return;
  const metresPerPixel=40075016.686*Math.cos(ship.lat*Math.PI/180)/(256*2**map.getZoom());
  L.geoJSON(route.geometry,{pane:'hazard-zone',interactive:false,style:{color:color(near.kind==='cable'?'cable':'pipeline'),weight:2*metres/metresPerPixel,opacity:.22,lineCap:'round',lineJoin:'round'}}).addTo(hazardLayer);
  $('hazard-label').textContent=`${near.kind} hazard zone (≤ ${fixed(metres/1000,1)} km)`;$('hazard-label').hidden=false;
}
function renderMap(){
  const highlighted=[];
  for(const layer of [footprintLayer,routeLayer,distanceLayer,shipLayer,portLayer,hazardLayer,aisLayer])layer.clearLayers();
  if(state.document.scene?.footprint)L.geoJSON(state.document.scene.footprint,{interactive:false,style:{color:color('footprint'),weight:2,fillOpacity:.06}}).addTo(footprintLayer);
  renderRoutes(routeLayer);renderPorts(portLayer);
  const approximate=(state.document.context_lines||[]).filter(r=>r.placeholder||r.approximate);
  $('route-note').textContent=approximate.length?`Schematic routes: ${approximate.map(r=>r.name).join(', ')}. Distances follow supplied geometry.`:'';
  for(const [index,ship] of state.ships.entries()){
    if(number(ship.lat)&&number(ship.lon)){
      L.circleMarker([ship.lat,ship.lon],{radius:12,color:color(`risk-${ship.risk_level}`),weight:8,opacity:.28,fillOpacity:0,interactive:false}).addTo(shipLayer);
      const marker=L.circleMarker([ship.lat,ship.lon],{radius:ship.id===state.ship?8:6,color:ship.id===state.ship?'white':color(`risk-${ship.risk_level}`),fillColor:color(`risk-${ship.risk_level}`),weight:ship.id===state.ship?2:1,className:'ship-dot'}).addTo(shipLayer);
      marker.bindTooltip(node('span',`Detected Vessel - ${ship.display_number} · ${ship.risk_level} risk`));
      marker.on('click',()=>selectShip(ship.id));const element=marker.getElement();element.dataset.shipId=ship.id;element.setAttribute('tabindex','0');element.setAttribute('role','button');element.setAttribute('aria-label',`Select vessel ${ship.display_number}`);
      if(ship.risk_level==='high'||ship.id===state.ship)highlighted.push([ship.id===state.ship,marker]);
      element.addEventListener('keydown',event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();selectShip(ship.id);}});
    }
    if(((state.step===4&&(ship.id===state.ship||(ship.nearest_infrastructure?.distance_m??Infinity)<=10000))||(state.step>=6&&ship.id===state.ship))&&ship.nearest_infrastructure?.line){
      const line=addDistance(ship.nearest_infrastructure.line.map(([lon,lat])=>[lat,lon]),distanceText(ship.nearest_infrastructure),index,state.step>=6||index<8);
      line.getElement().dataset.shipId=ship.id;
    }
  }
  if(state.step===5){
    for(const [index,pair] of (state.document.close_ship_pairs||[]).entries()){
      const [ship,other]=pair.display_numbers.map(display=>state.ships.find(s=>s.display_number===display));
      if(!ship||!other)continue;
      addDistance([[ship.lat,ship.lon],[other.lat,other.lon]],distanceText(pair),index);
    }
  }
  if(state.step===3){
    if(state.land)L.geoJSON(state.land.collection,{interactive:false,style:{fillColor:'#eee',color:'#b3b3b3',weight:.7,fillOpacity:1}}).addTo(aisLayer);
    renderRoutes(aisLayer);renderPorts(aisLayer,true);
    const positions=state.document.ais_positions||[];
    for(const position of positions){
      const arrow=node('span',undefined,number(position.course)?'ais-arrow':'ais-unknown');
      if(number(position.course))arrow.style.transform=`rotate(${position.course}deg)`;
      const marker=L.marker([position.lat,position.lon],{icon:L.divIcon({html:arrow,className:'ais-icon',iconSize:[18,24],iconAnchor:[9,12]})}).addTo(aisLayer);
      if(present(position.mmsi))marker.getElement().dataset.mmsi=String(position.mmsi);
      marker.bindTooltip(node('span',`${valueText(position.name)} · MMSI ${valueText(position.mmsi)}${number(position.course)?'':' · course not available'}`));
      const ship=state.ships.find(s=>s.ais_status==='matched'&&String(s.ais?.mmsi)===String(position.mmsi));
      if(ship){
        marker.on('click',()=>selectShip(ship.id));
        const element=marker.getElement();element.setAttribute('aria-label',`Select vessel ${ship.display_number} from AIS`);
        element.addEventListener('keydown',event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();selectShip(ship.id);}});
      }
    }
    $('ais-note').textContent=positions.length?'Triangles follow reported course; circles indicate unavailable course.':'No received AIS positions in this scene footprint.';
  }
  for(const [,marker] of highlighted.sort((a,b)=>Number(a[0])-Number(b[0])))marker.bringToFront();
  renderHazard(selected()||{});
}
function fitMap(){
  map.invalidateSize({pan:false});if(state.step===3)aisMap.invalidateSize({pan:false});
  const ship=selected();
  if(state.step>=6&&ship&&number(ship.lat)&&number(ship.lon)){
    const bounds=L.latLngBounds([[ship.lat,ship.lon]]);
    if(ship.nearest_infrastructure?.line)bounds.extend(ship.nearest_infrastructure.line.map(([lon,lat])=>[lat,lon]));
    map.fitBounds(bounds,{padding:[45,45],maxZoom:12,animate:false});
  }else{
    let bounds=state.step===1?footprintLayer.getBounds():shipLayer.getBounds();
    if(!bounds.isValid())bounds=footprintLayer.getBounds();
    if(state.step===4&&distanceLayer.getBounds().isValid())bounds.extend(distanceLayer.getBounds());
    if(bounds.isValid())map.fitBounds(bounds,{padding:[40,40],maxZoom:10,animate:false});
  }
  if(state.step===3)aisMap.setView(map.getCenter(),map.getZoom(),{animate:false});
  placeDistanceLabels();
  if(state.step===3)placePortLabels(aisMap);
}
function reasonBox(ship){
  const box=node('div',undefined,'reasons');
  for(const term of [...(ship.reasons||[]),...(ship.context||[])]){
    const row=node('div',undefined,'reason-row');row.append(node('span',state.labels[term.label]||term.label),node('strong',number(term.points)?`${term.points>0?'+':''}${term.points}`:unavailable));box.append(row);
  }
  if(!box.children.length)box.append(node('p','No recorded risk terms.'));
  const total=node('div',undefined,'reason-row total');total.append(node('span','Total'),node('strong',pointsText(ship.total_points)));box.append(total);return box;
}
function headline(ship){
  const identity=ship.ais_status==='matched'?'Matched vessel':ship.ais_status==='no_ais_coverage'?'Vessel without AIS coverage':'Dark vessel';
  const parts=[identity];if(number(ship.length_m))parts.push(`about ${lengthText(ship.length_m)}`);
  if(ship.nearest_infrastructure)parts.push(`${distanceText(ship.nearest_infrastructure)} from ${ship.nearest_infrastructure.name}`);
  return parts.join(', ');
}
function chipFor(ship){
  if(!ship.chip_image_path)return node('p',unavailable);
  const image=node('img',undefined,'chip');image.alt=`Radar chip for vessel ${ship.display_number}`;
  image.src=`/data/runs/${encodeURIComponent(state.scene)}/${ship.chip_image_path.split('/').map(encodeURIComponent).join('/')}`;
  image.addEventListener('error',()=>image.replaceWith(node('p',unavailable)),{once:true});return image;
}
function authorityIcon(kind){
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('viewBox','0 0 28 28');svg.setAttribute('fill','none');svg.setAttribute('stroke','currentColor');svg.setAttribute('stroke-width','1.8');svg.setAttribute('aria-hidden','true');
  const path=document.createElementNS(svg.namespaceURI,'path');
  path.setAttribute('d',kind===0?'M14 2L24 7V17Q22 24 14 26Q6 24 4 17V7ZM11 11H17V20H11ZM12 8H16V11':kind===1?'M2 17H26L22 24H7ZM8 17V11H20V17M14 11V3M10 7H18':'M14 2A12 12 0 1 0 14 26A12 12 0 1 0 14 2M2 14H26M14 2C6 8 6 20 14 26C22 20 22 8 14 2M14 2V26');svg.append(path);return svg;
}
function renderDetail(){
  const detail=$('detail');detail.replaceChildren();$('risk-panel').replaceChildren();$('chip-slot').replaceChildren();
  if(state.step<6)return;
  const ship=selected();if(!ship){detail.append(node('p',unavailable));return;}
  detail.dataset.risk=ship.risk_level;$('risk-panel').dataset.risk=ship.risk_level;
  detail.append(node('p',state.step===7?`${ship.risk_level} INFRASTRUCTURE RISK · ${pointsText(ship.total_points)}`:`${ship.risk_level} · ${pointsText(ship.total_points)}`,'risk-strip'),node('p',headline(ship),'headline'),node('h2',`Detected Vessel - ${ship.display_number} · ${ship.risk_level} risk`),node('p',`${fixed(ship.lat,5)}° N, ${fixed(ship.lon,5)}° E`,'coordinates'));
  if(state.step===6){
    const facts=node('div',undefined,'facts');
    for(const [label,value] of [['Seen',seenText(state.document.acquisition_time)],['Nearest infrastructure',nearestText(ship)],['Waters',ship.waters]])facts.append(node('p',`${label}: ${valueText(value)}`));
    detail.append(facts,node('h3',`Why the rank is ${ship.risk_level}?`),reasonBox(ship));
  }else{
    detail.append(node('h3','Draft goes to (after analyst review)'));
    const recipients=node('div',undefined,'recipients');
    ['Coast guard','Navy patrol',`MRCC ${valueText(ship.nearest_port||state.document.scene_nearest_port)}`].forEach((title,index)=>{
      const chip=node('div',undefined,'recipient'),label=node('div');label.append(node('strong',title),node('small','pending review'));chip.append(authorityIcon(index),label);recipients.append(chip);
    });
    detail.append(recipients,node('h3','Vessel identification'));
    const fields=node('dl',undefined,'identification');
    for(const [label,value] of [['Name',ship.ais?.name],['MMSI',ship.ais?.mmsi],['Length',lengthText(ship.length_m)],['Speed',fixed(ship.ais?.speed_knots,1,' kn')],['Course',fixed(ship.ais?.course_degrees,1,'°')],['Probable type',ship.type_label]]){
      const group=node('div');group.append(node('dt',label),node('dd',valueText(value)));fields.append(group);
    }
    detail.append(fields);$('chip-slot').append(chipFor(ship));
    const risk=$('risk-panel');risk.append(node('h2','Risk analysis'));
    const threshold=state.document.viewmodel?.high_min;
    if(number(threshold)&&threshold>0){const bar=node('progress');bar.max=2*threshold;bar.value=ship.total_points;bar.setAttribute('aria-label','Risk points');risk.append(bar,node('p',`${pointsText(ship.total_points)} · high ≥ ${threshold}`,'progress-label'));}
    risk.append(reasonBox(ship));
  }
}
function renderStep(fit=true){
  const [title,description]=steps[state.step-1];document.body.dataset.step=state.step;
  $('step-number').textContent=`${state.step} / 7`;$('step-title').textContent=title;$('step-description').textContent=description;
  document.querySelectorAll('.step-dot').forEach((dot,index)=>{dot.classList.toggle('complete',index<state.step);if(index+1===state.step)dot.setAttribute('aria-current','step');else dot.removeAttribute('aria-current');});
  $('back').hidden=state.step===1;$('back').disabled=state.step===1;$('next').hidden=state.step===7;$('next').disabled=state.step===7;$('start-over').hidden=state.step!==7;
  $('detail').hidden=state.step<6;$('risk-panel').hidden=state.step!==7;$('ais-panel').hidden=state.step!==3;$('radar-caption').hidden=state.step!==3;$('chip-slot').hidden=state.step!==7;$('vessel-panel').hidden=state.step>=6;
  const cards=$('cards');cards.classList.toggle('compact-cards',state.step>=6);
  if(state.step>=6)document.querySelector('.map-column').append(cards);else $('vessel-panel').append(cards);
  renderStats();renderCards();renderMap();renderDetail();if(fit)fitMap();
}
function selectShip(id,navigate=true){
  const ship=state.ships.find(s=>s.id===id||String(s.display_number)===id);if(!ship)return;
  const focusClass=document.activeElement?.matches('.vessel-card')?'.vessel-card':document.activeElement?.matches('.ship-dot')?'.ship-dot':null;
  const aisFocus=document.activeElement?.matches('.ais-icon')?document.activeElement.dataset.mmsi:null;
  state.ship=ship.id;renderCards();renderMap();renderDetail();
  if(state.step>=6)fitMap();else map.panTo([ship.lat,ship.lon],{animate:false});
  const card=$('cards').querySelector(`[data-ship-id="${CSS.escape(ship.id)}"]`);
  if(card){const bounds=card.getBoundingClientRect(),list=$('cards').getBoundingClientRect();if(bounds.top<list.top)$('cards').scrollTop+=bounds.top-list.top;else if(bounds.bottom>list.bottom)$('cards').scrollTop+=bounds.bottom-list.bottom;}
  if(focusClass)document.querySelector(`${focusClass}[data-ship-id="${CSS.escape(ship.id)}"]`)?.focus({preventScroll:true});
  else if(present(aisFocus))document.querySelector(`.ais-icon[data-mmsi="${CSS.escape(aisFocus)}"]`)?.focus({preventScroll:true});
  if(navigate)writeLocation();
}
async function loadScene(scene,step,requestedShip,historyMode='replace'){
  const generation=++state.generation;$('message').hidden=false;$('message').textContent='Loading cached scene…';
  const [doc,land]=await Promise.all([read(`/data/runs/${encodeURIComponent(scene)}/ships.json`),read(`/api/land?scene=${encodeURIComponent(scene)}`)]);
  if(generation!==state.generation)return;if(doc.scene_id!==scene)throw new Error('The cached scene identity does not match the selected scene.');
  state.scene=scene;state.step=step;state.document=doc;state.land=land;
  state.ships=[...(doc.ships||[])].sort((a,b)=>(b.total_points??-Infinity)-(a.total_points??-Infinity)||(a.display_number??Infinity)-(b.display_number??Infinity));
  state.ship=state.ships.find(s=>s.id===requestedShip||String(s.display_number)===requestedShip)?.id||state.ships[0]?.id||null;
  renderLand();$('scene-picker').value=scene;
  const utc=dateParts(doc.acquisition_time),sofia=dateParts(doc.acquisition_time,'Europe/Sofia');
  $('scene-time').textContent=`${valueText(doc.scene?.satellite)} · ${utc.date} · ${sofia.time} Sofia / ${utc.time} UTC`;
  $('provenance').textContent=`Product: ${valueText(doc.product_name||doc.scene_id)} · Acquisition: ${valueText(doc.acquisition_time)}`;
  $('message').hidden=state.ships.length>0;$('message').textContent='No vessel cards are available for this scene.';
  renderStep();if(historyMode)writeLocation(historyMode==='replace');
}
function changeStep(step){if(!state.document)return;state.step=Math.max(1,Math.min(7,step));renderStep();writeLocation();}
function showError(error){$('message').hidden=false;$('message').textContent=error.message;}
async function initialise(){
  steps.forEach(([title],index)=>{const dot=node('button',undefined,'step-dot');dot.type='button';dot.setAttribute('aria-label',`Step ${index+1}: ${title}`);dot.addEventListener('click',()=>changeStep(index+1));$('step-dots').append(dot);});
  $('back').addEventListener('click',()=>changeStep(state.step-1));$('next').addEventListener('click',()=>changeStep(state.step+1));$('start-over').addEventListener('click',()=>changeStep(1));
  const [scenes,basemap,labels]=await Promise.all([read('/api/scenes'),read('/api/basemap'),read('/api/labels')]);scenes.sort((x,y)=>String(y.acquisition_time).localeCompare(String(x.acquisition_time)));state.labels=labels;state.basemap=basemap;
  if(basemap){
    // Cached overview tiles fill transparent gaps at the edge of finer caches.
    L.tileLayer(basemap.url,{minNativeZoom:basemap.min_zoom,maxNativeZoom:basemap.min_zoom,minZoom:2,maxZoom:18,noWrap:true}).addTo(map);
    if(basemap.max_zoom>10)L.tileLayer(basemap.url,{minNativeZoom:basemap.min_zoom,maxNativeZoom:10,minZoom:2,maxZoom:18,noWrap:true}).addTo(map);
    L.tileLayer(basemap.url,{minNativeZoom:basemap.min_zoom,maxNativeZoom:basemap.max_zoom,minZoom:2,maxZoom:18,noWrap:true,attribution:node('span',basemap.attribution).outerHTML}).addTo(map);
    const year=present(basemap.acquisition_year)&&!basemap.attribution.includes(String(basemap.acquisition_year))?` ${basemap.acquisition_year}`:'';
    $('basemap-credit').textContent=` · basemap ${basemap.attribution}${year}`;
  }
  // Scene labels come from each prepared document; no port or date is invented.
  await Promise.all(scenes.map(async scene=>{const doc=await read(`/data/runs/${encodeURIComponent(scene.scene_id)}/ships.json`);scene.label=sceneLabel(doc);}));
  for(const scene of scenes){const option=node('option',scene.label);option.value=scene.scene_id;option.title=scene.scene_id;$('scene-picker').append(option);}
  $('scene-picker').addEventListener('change',()=>loadScene($('scene-picker').value,1,null,'push').catch(showError));
  if(!scenes.length)throw new Error('No cached scenes with ships.json are available.');
  const initial=parseLocation();if(initial.scene&&!scenes.some(s=>s.scene_id===initial.scene))throw new Error('The requested scene is not available. Choose a cached scene above.');
  await loadScene(initial.scene||scenes[0].scene_id,initial.step,initial.ship);
  // Back/Forward cancels pending scene reads, including a return to the already loaded scene.
  addEventListener('popstate',()=>{++state.generation;const query=parseLocation();if(!scenes.some(s=>s.scene_id===query.scene)){showError(new Error('The requested scene is not available.'));return;}
    if(query.scene!==state.scene)loadScene(query.scene,query.step,query.ship,false).catch(showError);else{
      state.step=query.step;state.ship=state.ships.find(s=>s.id===query.ship||String(s.display_number)===query.ship)?.id||state.ships[0]?.id;
      $('scene-picker').value=state.scene;$('message').hidden=state.ships.length>0;$('message').textContent='No vessel cards are available for this scene.';renderStep();}});
}
initialise().catch(showError);
