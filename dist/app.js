const cropNames = {potato:'Aloo', wheat:'Gehu', paddy:'Dhaan', mustard:'Sarson', onion:'Pyaaz'};
let availableCrops=[];
let availableDistricts=[];
function cropLabel(crop){return cropNames[crop]||availableCrops.find(item=>item.key===crop)?.label||String(crop||'').replaceAll('-',' ').replace(/\b\w/g,char=>char.toUpperCase());}
let currentAlerts=[];
let lastAdvisory=null;
let toastTimer;

function inr(value){return '₹'+Math.round(value).toLocaleString('en-IN');}
function showToast(message){
  const toast=document.getElementById('toast'); toast.textContent=message; toast.classList.add('show');
  clearTimeout(toastTimer); toastTimer=setTimeout(()=>toast.classList.remove('show'),2800);
}
function renderTopAlerts(){renderAlerts('All',true);}
function renderAlerts(filter='All',top=false){
  const list=currentAlerts.filter(a=>filter==='All'||a.district===filter);
  const target=document.getElementById(top?'topAlerts':'alertQueue');
  target.replaceChildren();
  if(!list.length){const empty=document.createElement('div');empty.className='empty-state';empty.textContent='No verified alerts from the currently imported UP market records.';target.appendChild(empty);return;}
  list.slice(0,top?3:undefined).forEach(alert=>{
    const item=document.createElement('div');item.className=top?'alert-item':'queue-item';
    const dot=document.createElement('i');dot.className=`severity-dot ${alert.severity==='high'?'high':''}`;item.appendChild(dot);
    const copy=document.createElement('div');const strong=document.createElement('strong');strong.textContent=`${alert.district} · ${cropNames[alert.crop]||alert.crop}`;copy.appendChild(strong);
    const small=document.createElement('small');small.textContent=`${alert.market} · ${formatReportedAt(alert.reported_on)} · ${alert.reference_name} reference`;copy.appendChild(small);item.appendChild(copy);
    const gap=document.createElement('span');gap.className=top?'alert-value':'queue-gap';gap.textContent=`−${alert.gap_pct}%`;item.appendChild(gap);target.appendChild(item);
  });
}
function renderDistricts(){
  const counts=Object.fromEntries(availableDistricts.map(item=>[item.key,currentAlerts.filter(a=>a.district===item.key).length]));
  const grid=document.getElementById('districtGrid');grid.replaceChildren();
  Object.entries(counts).forEach(([name,count])=>{const button=document.createElement('button');button.className=`district-tile ${count?'high':'low'}`;button.dataset.district=name;button.title=`Filter to ${name}`;button.innerHTML=`<strong>${name}</strong><small>${count} verified alert${count===1?'':'s'}</small>`;button.addEventListener('click',()=>{document.getElementById('alertFilter').value=name;renderAlerts(name);document.getElementById('alertQueue').scrollIntoView({behavior:'smooth',block:'center'});});grid.appendChild(button);});
}
function renderAdvisory(){
  const crop=document.getElementById('crop').value,district=document.getElementById('district').value,qtyField=document.getElementById('qty');
  const qty=qtyField.value?Math.max(1,Math.min(200,Number(qtyField.value)||1)):null;if(qty&&qtyField.value!==String(qty))qtyField.value=qty;
  document.getElementById('resultTitle').textContent=qty?`${cropLabel(crop)} · ${qty} quintal${qty===1?'':'s'}`:'No advisory yet';
  document.getElementById('resultLocation').textContent=`${district}, Uttar Pradesh`;
  if(!lastAdvisory){document.getElementById('recommendation').textContent='Generate an advisory to check official reports';document.getElementById('recommendationText').textContent='No local sample prices or forecast are substituted.';document.getElementById('officialPricePanel').hidden=true;document.getElementById('guardrailNote').hidden=true;document.getElementById('procurementNote').hidden=true;}
  return {crop,qty,district,best:lastAdvisory?.best_mandi,rows:lastAdvisory?.ranked_mandis||[],signal:lastAdvisory?.trend};
}
async function renderTrend(crop,toast=false){
  const button=document.getElementById('trendCropBtn'),name=cropLabel(crop);
  button.dataset.crop=crop;button.setAttribute('aria-label',`Selected crop: ${name}`);button.innerHTML=`${name} <span>⌄</span>`;
  document.querySelector('.trend-status').textContent='Loading imported history…';document.querySelector('.trend-change').textContent='—';document.querySelector('.trend-sub').textContent='Historical price movement is not a forecast.';
  const chartArea=document.querySelector('.chart-area'),emptyState=document.querySelector('.chart-empty');chartArea.classList.remove('chart-unavailable');emptyState.hidden=true;document.querySelector('.chart-line').setAttribute('d','');document.querySelector('.chart-fill').setAttribute('d','');document.querySelector('.arrival-line').setAttribute('d','');
  const apiBase=getApiBase();if(!apiBase){document.querySelector('.trend-status').textContent='Official history unavailable';return;}
  try{const response=await fetch(`${apiBase}/api/v1/market/history?commodity=${encodeURIComponent(crop)}`);if(!response.ok)throw new Error('history unavailable');const data=await response.json();applyTrend(data.trend);drawPriceHistory(data.series||[]);if(toast)showToast(data.series?.length?`${data.series.length} dated official observations loaded.`:'No imported history for this crop.');}
  catch(error){document.querySelector('.trend-status').textContent='Official history unavailable';if(toast)showToast('Could not load imported price history.');}
}
function applyTrend(trend){
  document.querySelector('.trend-status').textContent=trend.label;
  document.querySelector('.trend-change').textContent=trend.delta_pct==null?'—':`${trend.delta_pct>0?'+':''}${trend.delta_pct}%`;
  document.querySelector('.trend-sub').textContent=trend.forecast_available?'Forecast is generated from configured historical inputs.':'Imported price movement only · not a forecast';
}
function drawPriceHistory(series){
  const line=document.querySelector('.chart-line'),fill=document.querySelector('.chart-fill'),chartArea=document.querySelector('.chart-area'),emptyState=document.querySelector('.chart-empty');
  const requiredDates=10;if(series.length<requiredDates){const needed=requiredDates-series.length;document.querySelector('.trend-status').textContent=series.length?'Not enough history':'No verified history';document.querySelector('.chart-legend span').textContent=series.length?`${series.length} dated official reports · ${needed} more reporting date${needed===1?'':'s'} needed for a market-direction chart.`:'No imported Agmarknet report for this commodity in Uttar Pradesh.';chartArea.classList.add('chart-unavailable');emptyState.textContent=series.length?`Market direction will appear after ${needed} more dated official report${needed===1?'':'s'}.`:'No official history is available for this crop yet.';emptyState.hidden=false;return;}
  const prices=series.map(item=>Number(item.modal_price_inr_per_quintal)),low=Math.min(...prices),high=Math.max(...prices),span=Math.max(1,high-low);
  const points=prices.map((value,index)=>`${Math.round(index*600/(prices.length-1))},${Math.round(145-(value-low)/span*120)}`);
  const path=`M ${points.join(' L ')}`;line.setAttribute('d',path);fill.setAttribute('d',`${path} L 600,160 L 0,160 Z`);
  document.querySelector('.chart-legend span').textContent=`${series.length} dated official reports · ${series[0].reported_on} to ${series.at(-1).reported_on}`;
}
function activateView(name){
  const titles={overview:'Overview',advisory:'Live advisory',distress:'Distress alerts',freshness:'Data freshness'};
  document.getElementById('crumbTitle').textContent=titles[name]||'Overview';
  document.querySelectorAll('.nav-link').forEach(link=>link.classList.toggle('active',link.dataset.view===name));
  const target=document.getElementById(name);if(target)target.scrollIntoView({behavior:'smooth',block:'start'});
}
document.querySelectorAll('[data-view]').forEach(link=>link.addEventListener('click',event=>{event.preventDefault();activateView(link.dataset.view);}));
document.querySelectorAll('[data-jump]').forEach(button=>button.addEventListener('click',()=>activateView(button.dataset.jump)));
['crop','district','qty','coldStorage','ownVehicle'].forEach(id=>document.getElementById(id).addEventListener('change',()=>{lastAdvisory=null;renderAdvisory();if(id==='crop')renderTrend(document.getElementById('crop').value);}));
function getApiBase(){let apiBase=(window.KRISHISAHAY_API_BASE||'').trim().replace(/\/$/,'');if(!apiBase&&['localhost','127.0.0.1'].includes(location.hostname))apiBase='http://127.0.0.1:8000';return apiBase;}
let farmerCoordinates=null;
function formatReportedAt(value){return new Date(value).toLocaleDateString('en-IN',{day:'numeric',month:'short',year:'numeric',timeZone:'Asia/Kolkata'});}
function renderBackendAdvisory(data){
  const {slots,ranked_mandis:rows,best_mandi:best,trend,recommendation,msp,procurement}=data;
  lastAdvisory=data;
  const comparisons=data.official_price_comparisons||[],localReports=data.official_market_prices||[],nearest=data.nearest_official_reports||[];
  renderOfficialMarketPrices(comparisons.length?comparisons:(localReports.length?localReports:nearest),data.official_prices_note||'',slots,!comparisons.length&&!localReports.length&&nearest.length>0);
  document.getElementById('resultTitle').textContent=`${slots.crop_label} · ${slots.qty_quintals} quintal${slots.qty_quintals===1?'':'s'}`;
  document.getElementById('resultLocation').textContent=`${slots.district}, Uttar Pradesh`;
  const recommendationTitle=document.getElementById('recommendation'),recommendationText=document.getElementById('recommendationText');
  if(best?.net_take_home_inr!=null){const distance=best.road_distance_km==null?'the verified route':`${best.road_distance_km} km by road`;recommendationTitle.textContent=`Best estimated net · ${best.name}`;recommendationText.textContent=`Official modal price ${inr(best.modal_price_inr_per_quintal)}/q × ${slots.qty_quintals} quintals = ${inr(best.gross_revenue_inr)} gross. Less ${inr(best.transport_inr)} configured transport over ${distance}: ${inr(best.net_take_home_inr)} estimated net. Reported ${formatReportedAt(best.reported_at)}; local mandi, loading and storage fees are excluded.`;}else{recommendationTitle.textContent=rows.length?'Compare dated official reports':nearest.length?'Closest official reports outside selected radius':'No nearby official comparison available';recommendationText.textContent=recommendation.reason;}
  renderMspGuardrail(msp);
  renderProcurementGuidance(procurement);
  applyTrend(trend);
  lastAdvisory=data;
}
function renderMspGuardrail(msp){
  const note=document.getElementById('guardrailNote');note.replaceChildren();
  const icon=document.createElement('span');icon.className='guardrail-icon';icon.textContent='✓';note.appendChild(icon);
  const copy=document.createElement('p');
  const heading=document.createElement('strong');heading.textContent=msp.central_msp_eligible?'Official central MSP reference':'Non-MSP crop';copy.appendChild(heading);copy.appendChild(document.createElement('br'));
  if(msp.central_msp_eligible&&msp.current){
    copy.append(`${msp.crop_name}: ₹${Number(msp.current.rate_inr_per_quintal).toLocaleString('en-IN')}/q · ${msp.current.marketing_season}.`);
    if(msp.alternate_grade)copy.append(` ${msp.alternate_grade.crop_name}: ₹${Number(msp.alternate_grade.rate_inr_per_quintal).toLocaleString('en-IN')}/q.`);
    if(msp.upcoming)copy.append(` Upcoming: ₹${Number(msp.upcoming.rate_inr_per_quintal).toLocaleString('en-IN')}/q · ${msp.upcoming.marketing_season}.`);
    copy.append(` ${msp.procurement_status||'UP procurement availability is not connected; an MSP rate does not guarantee a sale.'}`);
    note.appendChild(copy);
    const source=document.createElement('a');source.href=msp.current.source_url;source.target='_blank';source.rel='noreferrer';source.textContent='Official MSP source';note.appendChild(source);
    if(msp.upcoming?.source_url){const upcoming=document.createElement('a');upcoming.href=msp.upcoming.source_url;upcoming.target='_blank';upcoming.rel='noreferrer';upcoming.textContent='Upcoming rate';note.appendChild(upcoming);}
  }else{
    copy.append(msp.procurement_status||'Central MSP does not apply to this crop. UP storage and intervention services are not connected in this demo.');note.appendChild(copy);
    const source=document.createElement('a');source.href='https://upmandiparishad.upsdc.gov.in/';source.target='_blank';source.rel='noreferrer';source.textContent='UP Mandi Parishad';note.appendChild(source);
  }
}
function renderProcurementGuidance(procurement){
  const note=document.getElementById('procurementNote');note.replaceChildren();
  if(!procurement){note.hidden=true;return;}
  note.hidden=false;
  const icon=document.createElement('span');icon.className='guardrail-icon';icon.textContent='↗';note.appendChild(icon);
  const copy=document.createElement('p');const heading=document.createElement('strong');heading.textContent=procurement.program_available?'UP paddy procurement · '+procurement.season:'UP procurement status';copy.appendChild(heading);copy.appendChild(document.createElement('br'));
  if(procurement.program_available){
    copy.append('Published regional schedule: '+procurement.regional_windows.map(window=>`${window.region}: ${formatReportedAt(window.start+'T12:00:00+05:30')}–${formatReportedAt(window.end+'T12:00:00+05:30')}`).join('; ')+`. ${Number(procurement.reported_centres).toLocaleString('en-IN')} centers were reported on ${formatReportedAt(procurement.reported_on+'T12:00:00+05:30')}; this is a dated statewide update, not a live count. `+procurement.district_center_status);
  }else copy.append(procurement.district_center_status||procurement.status);
  note.appendChild(copy);
  const link=document.createElement('a');link.href=procurement.registration_url;link.target='_blank';link.rel='noreferrer';link.textContent=procurement.program_available?'e-Mandi registration & status':'Check e-Mandi';note.appendChild(link);
  if(procurement.program_available&&procurement.policy_source_url){const source=document.createElement('a');source.href=procurement.policy_source_url;source.target='_blank';source.rel='noreferrer';source.textContent='UP policy';note.appendChild(source);}
  if(procurement.program_available&&procurement.status_source_url){const update=document.createElement('a');update.href=procurement.status_source_url;update.target='_blank';update.rel='noreferrer';update.textContent='5 Nov center update';note.appendChild(update);}
}
function renderOfficialMarketPrices(rows,note,slots,proximityOnly=false){
  const panel=document.getElementById('officialPricePanel');panel.replaceChildren();panel.hidden=false;
  const heading=document.createElement('div');heading.className='official-price-heading';
  const title=document.createElement('div');const strong=document.createElement('strong');strong.textContent='Official UP mandi prices';title.appendChild(strong);
  const sub=document.createElement('small');sub.textContent=`${cropLabel(slots.crop)} · Uttar Pradesh · ${slots.qty_quintals} quintals · Agmarknet 2.0`;title.appendChild(sub);heading.appendChild(title);
  const pill=document.createElement('span');pill.className='official-source-pill';pill.textContent='Official market reports';heading.appendChild(pill);panel.appendChild(heading);
  const warning=document.createElement('p');warning.className='official-price-note';warning.textContent=(note||'Official reports are only shown after import.')+' Mandi pins: ';const bhuvanCredit=document.createElement('a');bhuvanCredit.href='https://bhuvan.nrsc.gov.in/';bhuvanCredit.target='_blank';bhuvanCredit.rel='noreferrer';bhuvanCredit.textContent='Bhuvan / NRSC (approximate)';warning.appendChild(bhuvanCredit);warning.append(' · Roads: ');const osmCredit=document.createElement('a');osmCredit.href='https://www.openstreetmap.org/copyright';osmCredit.target='_blank';osmCredit.rel='noreferrer';osmCredit.textContent='© OpenStreetMap contributors';warning.appendChild(osmCredit);panel.appendChild(warning);
  if(!rows.length){const empty=document.createElement('p');empty.className='official-price-empty';empty.textContent=note||`No official ${cropLabel(slots.crop)} report is currently archived for Uttar Pradesh.`;panel.appendChild(empty);return;}
  const wrap=document.createElement('div');wrap.className='official-price-table-wrap';const table=document.createElement('table');table.className='official-price-table';const thead=document.createElement('thead');const headRow=document.createElement('tr');
  ['Official mandi',proximityOnly?'Straight-line km†':'Road km*','Official ₹/q','Transport','Net estimate','Report date'].forEach(label=>{const th=document.createElement('th');th.textContent=label;headRow.appendChild(th);});thead.appendChild(headRow);table.appendChild(thead);
  const tbody=document.createElement('tbody');rows.forEach((row,index)=>{const tr=document.createElement('tr');const freshness=row.freshness==='stale'?'Stale · ':'';const distance=proximityOnly?`${row.approx_distance_km} km approx`:(row.road_distance_km==null?'Unavailable':`${row.road_distance_km} km`);const transport=proximityOnly?'Not estimated':(row.estimated_transport_inr==null?'—':inr(row.estimated_transport_inr));const net=proximityOnly?'Not estimated':(row.estimated_net_inr==null?'—':inr(row.estimated_net_inr));const values=[`${row.market} · ${row.district}`,distance,`${inr(row.modal_price_inr_per_quintal)}/q`,transport,net,freshness+formatReportedAt(row.reported_on)];values.forEach((value,column)=>{const td=document.createElement('td');td.textContent=value;if(index===0&&column===0&&row.estimated_net_inr!=null){const badge=document.createElement('span');badge.className='best-pill';badge.textContent='Best est.';td.append(' ',badge);}tr.appendChild(td);});tbody.appendChild(tr);});table.appendChild(tbody);wrap.appendChild(table);panel.appendChild(wrap);
}
async function requestBackendAdvisory(){
  const apiBase=getApiBase();if(!apiBase)throw new Error('Backend is not configured');
  const qty=Number(document.getElementById('qty').value);if(!Number.isInteger(qty)||qty<1||qty>200){showToast('Enter a quantity from 1 to 200 quintals.');return null;}
  const button=document.getElementById('runQuery');button.disabled=true;button.setAttribute('aria-busy','true');
  try{
    const response=await fetch(`${apiBase}/api/v1/advisory/query`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({crop:document.getElementById('crop').value,qty_quintals:Number(document.getElementById('qty').value),district:document.getElementById('district').value,cold_storage:document.getElementById('coldStorage').checked,own_vehicle:document.getElementById('ownVehicle').checked,origin_latitude:farmerCoordinates?.latitude??null,origin_longitude:farmerCoordinates?.longitude??null})});
    if(!response.ok)throw new Error(`HTTP ${response.status}`);
    const data=await response.json();renderBackendAdvisory(data);return data;
  }finally{button.disabled=false;button.removeAttribute('aria-busy');}
}
document.getElementById('useLocation').addEventListener('click',()=>{
  const status=document.getElementById('originStatus');
  if(!('geolocation'in navigator)){status.textContent='Location is not available in this browser. A UP district-centroid route proxy will be used.';return;}
  const button=document.getElementById('useLocation');button.disabled=true;status.textContent='Waiting for device location permission…';
  navigator.geolocation.getCurrentPosition(position=>{farmerCoordinates={latitude:position.coords.latitude,longitude:position.coords.longitude};status.textContent='Location ready for this query. It will not be saved by KrishiSahay.';document.getElementById('clearLocation').hidden=false;button.disabled=false;},error=>{const messages={1:'Location permission was declined. A UP district-centroid route proxy will be used.',2:'Could not determine location. A UP district-centroid route proxy will be used.',3:'Location request timed out. A UP district-centroid route proxy will be used.'};status.textContent=messages[error.code]||'Location unavailable. A UP district-centroid route proxy will be used.';button.disabled=false;},{enableHighAccuracy:false,timeout:10000,maximumAge:300000});
});
document.getElementById('clearLocation').addEventListener('click',()=>{farmerCoordinates=null;document.getElementById('originStatus').textContent='Optional: use your device location for this query.';document.getElementById('clearLocation').hidden=true;});
document.getElementById('runQuery').addEventListener('click',async()=>{try{const data=await requestBackendAdvisory();showToast(data?.official_price_comparisons?.length?`Loaded ${data.official_price_comparisons.length} official price observations.`:data?.recommendation?.reason||'No nearby official observation is available.');}catch(error){showToast('Could not reach the advisory service. No sample prices were substituted.');}document.getElementById('resultPanel').scrollIntoView({behavior:'smooth',block:'center'});});
document.getElementById('alertFilter').addEventListener('change',event=>renderAlerts(event.target.value));
document.getElementById('trendCropBtn').addEventListener('click',()=>{const crops=availableCrops.map(item=>item.key);if(!crops.length)return;const current=document.getElementById('trendCropBtn').dataset.crop||crops[0];const next=crops[(crops.indexOf(current)+1)%crops.length];document.getElementById('crop').value=next;renderAdvisory();renderTrend(next,true);});
document.getElementById('syncButton').addEventListener('click',async()=>{const button=document.getElementById('syncButton');button.disabled=true;try{await refreshConsole();showToast('Feed status refreshed.');}catch(error){showToast('Could not reach market data status.');}finally{button.disabled=false;}});
document.getElementById('exportCsv').addEventListener('click',()=>{if(!currentAlerts.length){showToast('There are no verified alerts to export.');return;}const rows=[['District','Crop','Mandi','Modal price (INR/q)','Official reference (INR/q)','Gap %','Severity','Reporting date','Source'],...currentAlerts.map(a=>[a.district,a.crop,a.market,a.modal_price_inr_per_quintal,a.reference_floor_inr_per_quintal,a.gap_pct,a.severity,a.reported_on,a.source])];const csv=rows.map(row=>row.map(value=>{let text=String(value??'');if(/^[=+@\-]/.test(text))text=`'${text}`;return `"${text.replaceAll('"','""')}"`;}).join(',')).join('\n');const blob=new Blob([csv],{type:'text/csv;charset=utf-8'});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download='krishisahay-up-verified-alerts.csv';a.click();URL.revokeObjectURL(url);showToast('Verified alert summary exported.');});
document.getElementById('speakBtn').addEventListener('click',async()=>{if(!lastAdvisory?.best_mandi){showToast('A spoken price summary is unavailable without an official observation.');return;}const apiBase=getApiBase();if(!apiBase){showToast('Audio replies are not connected on this hosted preview yet.');return;}const button=document.getElementById('speakBtn');const {slots,best_mandi:best}=lastAdvisory;const netSummary=best.net_take_home_inr!=null?` अनुमानित शुद्ध रकम ${best.net_take_home_inr} रुपये है, जिसमें अनुमानित ढुलाई ${best.transport_inr} रुपये शामिल है।`:' ढुलाई और शुद्ध रकम का अनुमान अभी उपलब्ध नहीं है।';const message=`${slots.crop_label} के लिए ${best.name} की रिपोर्ट ${formatReportedAt(best.reported_at)} की है। दर्ज भाव ${best.modal_price_inr_per_quintal} रुपये प्रति क्विंटल है।${netSummary} जाने से पहले आज का खरीदार भाव और स्थानीय मंडी शुल्क पक्का करें।`;button.disabled=true;button.textContent='Generating audio…';try{const response=await fetch(`${apiBase}/api/v1/voice/synthesize`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:message,language_code:'hi-IN'})});if(!response.ok)throw new Error('audio unavailable');const blob=await response.blob();const url=URL.createObjectURL(blob);const audio=new Audio(url);audio.addEventListener('ended',()=>URL.revokeObjectURL(url),{once:true});audio.addEventListener('error',()=>{URL.revokeObjectURL(url);showToast('Could not play the audio reply.');},{once:true});await audio.play();showToast('Playing Sarvam Hindi audio reply.');}catch(error){showToast('Could not generate the audio reply.');}finally{button.disabled=false;button.textContent='Listen to the summary';}});
function populateOfficialOptions(options){
  availableCrops=Array.isArray(options.crops)?options.crops:[];availableDistricts=Array.isArray(options.districts)?options.districts:[];
  const replaceOptions=(element,items,selected,label)=>{const prior=element.value;element.replaceChildren();items.forEach(item=>{const option=document.createElement('option');option.value=item.key;option.textContent=item.label;element.appendChild(option);});element.disabled=!items.length;if(items.length)element.value=items.some(item=>item.key===prior)?prior:(items.some(item=>item.key===selected)?selected:items[0].key);};
  replaceOptions(document.getElementById('crop'),availableCrops,'potato');
  replaceOptions(document.getElementById('district'),availableDistricts,'Barabanki');
  const filter=document.getElementById('alertFilter'),current=filter.value;filter.replaceChildren();const all=document.createElement('option');all.value='All';all.textContent='All districts';filter.appendChild(all);availableDistricts.forEach(item=>{const option=document.createElement('option');option.value=item.key;option.textContent=item.label;filter.appendChild(option);});filter.value=availableDistricts.some(item=>item.key===current)?current:'All';
}
async function refreshConsole(){
  const apiBase=getApiBase();if(!apiBase)return;
  try{
    // Connection-critical content is loaded first. Optional alerts and anonymous
    // analytics must never make the whole console look offline.
    const [statusResponse,optionsResponse]=await Promise.all([fetch(`${apiBase}/api/v1/market/status`),fetch(`${apiBase}/api/v1/market/options`)]);
    if(!statusResponse.ok||!optionsResponse.ok)throw new Error('console data unavailable');
    const status=await statusResponse.json(),options=await optionsResponse.json();populateOfficialOptions(options);
    const [alertResult,signalsResult]=await Promise.allSettled([fetch(`${apiBase}/api/v1/govt/distress`),fetch(`${apiBase}/api/v1/analytics/signals?days=7`)]);
    const alertResponse=alertResult.status==='fulfilled'?alertResult.value:null;
    const signalsResponse=signalsResult.status==='fulfilled'?signalsResult.value:null;
    const alertData=alertResponse?.ok?await alertResponse.json():{alerts:[],unavailable:'Official MSP alert status is temporarily unavailable.'};
    const signals=signalsResponse?.ok?await signalsResponse.json():null;currentAlerts=alertData.alerts||[];
    document.getElementById('statMarkets').textContent=Number(status.stored_up_markets||0).toLocaleString('en-IN');
    document.getElementById('statFresh').textContent=status.fresh_percent==null?'—':`${status.fresh_percent}%`;
    document.getElementById('statFreshNote').textContent=`${Number(status.fresh_up_records||0)} fresh · ${Number(status.stale_up_records||0)} stale records`;
    document.getElementById('statAlerts').textContent=String(currentAlerts.length);
    document.getElementById('statQueries').textContent=signals?Number(signals.query_count||0).toLocaleString('en-IN'):'—';
    document.getElementById('statQueriesNote').textContent=signals?`${Number(signals.completed_query_count||0).toLocaleString('en-IN')} complete · last ${signals.days} days · no personal data stored`:'Anonymized activity data is unavailable';
    document.getElementById('alertCount').textContent=String(currentAlerts.length);
    document.getElementById('alertBasis').textContent=alertData.unavailable;
    const freshnessPercent=status.fresh_percent==null?null:Math.max(0,Math.min(100,Number(status.fresh_percent)));
    document.getElementById('freshPercent').textContent=freshnessPercent==null?'—':`${freshnessPercent}%`;
    document.querySelector('.score-ring').style.setProperty('--freshness-percent',`${freshnessPercent??0}%`);
    document.querySelector('.freshness-bar span').style.width=`${freshnessPercent??0}%`;
    document.getElementById('officialRecordCount').textContent=Number(status.stored_up_records||0).toLocaleString('en-IN');
    document.getElementById('staleRecordCount').textContent=Number(status.stale_up_records||0).toLocaleString('en-IN');
    document.getElementById('marketRecordCount').textContent=status.stored_up_records?`${Number(status.stored_up_records).toLocaleString('en-IN')} official UP observations archived`:'Official feed has no imported records';
    document.getElementById('lastSync').textContent=status.last_sync?.finished_at?`Last import ${formatReportedAt(status.last_sync.finished_at)} · ${status.last_sync.status}`:status.configured?'Feed configured · no successful import yet':'Feed credentials not configured';
    document.getElementById('marketSourceBadge').lastChild.textContent=status.stored_up_records?' Official price feed':' No imported records';
    document.getElementById('marketSourceState').textContent=status.stored_up_records?`${Number(status.stored_up_records).toLocaleString('en-IN')} records archived`:'Waiting for import';
    document.getElementById('dataBadge').lastChild.textContent=status.stored_up_records?' Official UP data':' No imported data';
    document.getElementById('updatedLabel').textContent=status.last_sync?.finished_at?`Last import · ${formatReportedAt(status.last_sync.finished_at)}`:'Waiting for imported records';
    renderTopAlerts();renderAlerts(document.getElementById('alertFilter').value);renderDistricts();renderAdvisory();if(availableCrops.length)renderTrend(document.getElementById('crop').value);
  }catch(error){document.getElementById('dataBadge').lastChild.textContent=' Backend unavailable';}
}
const voiceButton=document.getElementById('voiceBtn');
let voiceSocket=null,voiceStream=null,voiceContext=null,voiceSource=null,voiceProcessor=null,voiceMute=null,voiceTranscript='';
const voiceStatus=document.getElementById('voiceStatus');
function releaseMicrophone(){
  if(voiceProcessor){voiceProcessor.port.onmessage=null;voiceProcessor.disconnect();voiceProcessor=null;}
  if(voiceSource){voiceSource.disconnect();voiceSource=null;}
  if(voiceMute){voiceMute.disconnect();voiceMute=null;}
  if(voiceStream){voiceStream.getTracks().forEach(track=>track.stop());voiceStream=null;}
  if(voiceContext){voiceContext.close().catch(()=>{});voiceContext=null;}
}
function stopVoiceCapture(message='Microphone stopped.',notifyProvider=true){
  const socket=voiceSocket;
  releaseMicrophone();
  voiceButton.classList.remove('listening');voiceButton.setAttribute('aria-label','Start microphone');voiceButton.title='Start microphone';
  if(notifyProvider&&socket&&socket.readyState===WebSocket.OPEN){
    voiceButton.disabled=true;voiceStatus.textContent='Finishing transcription…';socket.send(JSON.stringify({event:'end'}));
    setTimeout(()=>{if(voiceSocket===socket){voiceSocket=null;socket.close();voiceButton.disabled=false;voiceStatus.textContent=message;}},2500);
    return;
  }
  if(socket&&socket.readyState< WebSocket.CLOSING)socket.close();
  voiceSocket=null;voiceButton.disabled=false;if(message)voiceStatus.textContent=message;
}
function pcmToBase64(buffer){const bytes=new Uint8Array(buffer);let binary='';for(let i=0;i<bytes.length;i+=1)binary+=String.fromCharCode(bytes[i]);return btoa(binary);}
function applyTranscriptSlots(transcript){
  lastAdvisory=null;
  const lower=transcript.toLowerCase();
  if(/gehu|wheat|गेहूं|गेहूँ/.test(lower))document.getElementById('crop').value='wheat';
  else if(/dhaan|paddy|धान/.test(lower))document.getElementById('crop').value='paddy';
  else if(/sarson|mustard|सरसों/.test(lower))document.getElementById('crop').value='mustard';
  else if(/pyaaz|onion|प्याज|प्याज़/.test(lower))document.getElementById('crop').value='onion';
  else if(/aloo|potato|आलू/.test(lower))document.getElementById('crop').value='potato';
  const normalized=lower.replace(/[०-९]/g,char=>String('०१२३४५६७८९'.indexOf(char)));
  const qtyMatch=normalized.match(/\b(\d{1,3})\s*(?:quintal|q|क्विंटल)/);
  if(qtyMatch)document.getElementById('qty').value=qtyMatch[1];
  availableDistricts.forEach(({key})=>{if(lower.includes(key.toLowerCase()))document.getElementById('district').value=key;});
  renderAdvisory();
}
async function startVoiceCapture(){
  if(!navigator.mediaDevices?.getUserMedia){showToast('Microphone capture is unavailable here. Type the query instead.');return;}
  const apiBase=getApiBase();
  if(!apiBase){showToast('Live voice is not connected on this hosted preview yet. Type the query or choose a sample.');return;}
  const wsUrl=apiBase.replace(/^https:/,'wss:').replace(/^http:/,'ws:')+'/ws/voice';
  try{
    voiceContext=new AudioContext({sampleRate:16000});
    voiceStream=await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,echoCancellation:true,noiseSuppression:true,autoGainControl:true}});
    if(voiceContext.state==='suspended')await voiceContext.resume();
    await voiceContext.audioWorklet.addModule('./pcm-worklet.js');
    voiceSource=voiceContext.createMediaStreamSource(voiceStream);
    voiceProcessor=new AudioWorkletNode(voiceContext,'krishisahay-pcm');
    voiceMute=voiceContext.createGain();voiceMute.gain.value=0;
    voiceSocket=new WebSocket(wsUrl);
    voiceButton.classList.add('listening');voiceButton.setAttribute('aria-label','Stop microphone');voiceButton.title='Stop microphone';
    voiceStatus.textContent='Connecting securely to speech service…';voiceTranscript='';
    voiceSocket.onopen=()=>{voiceSource.connect(voiceProcessor);voiceProcessor.connect(voiceMute);voiceMute.connect(voiceContext.destination);voiceStatus.textContent='Listening · your words will appear here';};
    voiceProcessor.port.onmessage=event=>{if(voiceSocket?.readyState===WebSocket.OPEN)voiceSocket.send(JSON.stringify({event:'audio_input',audio:pcmToBase64(event.data)}));};
    voiceSocket.onmessage=event=>{
      let payload;try{payload=JSON.parse(event.data);}catch{return;}
      if(payload.type==='error'){const message=payload.message||'Speech service failed. Type the query instead.';stopVoiceCapture(message,false);showToast(message);return;}
      if(payload.type==='connected'){voiceStatus.textContent='Connected · speak now';return;}
      const transcript=payload.transcript||payload.text||payload.data?.transcript;
      if(payload.event==='transcript.partial'&&transcript){document.getElementById('queryText').value=voiceTranscript+transcript;voiceStatus.textContent='Listening · review the transcript before use';}
      if(payload.event==='transcript.final'&&transcript){voiceTranscript+=transcript+' ';document.getElementById('queryText').value=voiceTranscript.trim();applyTranscriptSlots(voiceTranscript);voiceStatus.textContent='Transcript ready · check crop, quantity and district';showToast('Transcript ready. Check the extracted fields before generating the advisory.');}
      if(payload.event==='error'){const message=payload.message||'Speech service failed. Type the query instead.';stopVoiceCapture(message,false);showToast(message);}
      if(payload.event==='session.end')stopVoiceCapture('Transcription complete. You can edit the text before continuing.',false);
    };
    voiceSocket.onerror=()=>{stopVoiceCapture('Could not connect to speech service. Check configuration or type the query.',false);showToast('Could not connect to speech service. Type the query instead.');};
    voiceSocket.onclose=event=>{if(voiceSocket)stopVoiceCapture(event.code===1000?'Transcription stopped.':'Voice service connection closed. Type the query instead.',false);};
  }catch(error){stopVoiceCapture(error.name==='NotAllowedError'?'Microphone access is blocked. Allow microphone access for this site, or type the query.':'Microphone could not start. Check your device permissions, or type the query.',false);showToast(voiceStatus.textContent);}
}
voiceButton.addEventListener('click',()=>{if(voiceButton.classList.contains('listening'))stopVoiceCapture('Microphone stopped. You can edit the transcript.');else startVoiceCapture();});

renderTopAlerts();renderAlerts();renderDistricts();renderAdvisory();refreshConsole();

const revealObserver=window.IntersectionObserver?new IntersectionObserver(entries=>entries.forEach(entry=>{if(entry.isIntersecting){entry.target.classList.add('visible');revealObserver.unobserve(entry.target);}}),{threshold:.08}):null;
function startFallbackMotion(){document.body.classList.add('motion-fallback');document.querySelectorAll('.reveal').forEach(element=>revealObserver?.observe(element));}

const pageScrollScene=document.querySelector('.page-scroll-scene');
function updatePageScrollScene(){if(!pageScrollScene)return;const available=Math.max(document.documentElement.scrollHeight-window.innerHeight,1);const progress=Math.min(Math.max(window.scrollY/available,0),1);pageScrollScene.style.setProperty('--scene-grid-y',`${-Math.round(progress*240)}px`);pageScrollScene.style.setProperty('--scene-field-y',`${Math.round(progress*150)}px`);pageScrollScene.style.setProperty('--scene-orb-one-y',`${-Math.round(progress*220)}px`);pageScrollScene.style.setProperty('--scene-orb-two-y',`${Math.round(progress*185)}px`);}
window.addEventListener('scroll',updatePageScrollScene,{passive:true});window.addEventListener('resize',updatePageScrollScene);updatePageScrollScene();

const navObserver=new IntersectionObserver(entries=>entries.forEach(entry=>{if(entry.isIntersecting){const id=entry.target.id;if(['overview','advisory','distress','freshness'].includes(id)){document.querySelectorAll('.nav-link').forEach(link=>link.classList.toggle('active',link.dataset.view===id));document.getElementById('crumbTitle').textContent=({overview:'Overview',advisory:'Live advisory',distress:'Distress alerts',freshness:'Data freshness'})[id];}}}),{rootMargin:'-25% 0px -65% 0px'});
['overview','advisory','distress','freshness'].forEach(id=>navObserver.observe(document.getElementById(id)));

const canvas=document.getElementById('particles');const ctx=canvas.getContext('2d');let particles=[];let animFrame;
function resizeParticles(){const rect=canvas.getBoundingClientRect(),dpr=Math.min(window.devicePixelRatio||1,2);canvas.width=rect.width*dpr;canvas.height=rect.height*dpr;ctx.setTransform(dpr,0,0,dpr,0,0);particles=Array.from({length:38},()=>({x:Math.random()*rect.width,y:Math.random()*rect.height,r:Math.random()*1.6+.35,v:Math.random()*.23+.05,a:Math.random()*.42+.1,phase:Math.random()*Math.PI*2}));}
function drawParticles(){const rect=canvas.getBoundingClientRect();ctx.clearRect(0,0,rect.width,rect.height);particles.forEach(p=>{p.y-=p.v;p.x+=Math.sin(p.phase+=.009)*.13;if(p.y<-4){p.y=rect.height+4;p.x=Math.random()*rect.width;}ctx.beginPath();ctx.arc(p.x,p.y,p.r,0,Math.PI*2);ctx.fillStyle=`rgba(220,238,202,${p.a})`;ctx.fill();});animFrame=requestAnimationFrame(drawParticles);}
if(ctx){resizeParticles();drawParticles();window.addEventListener('resize',resizeParticles);document.addEventListener('visibilitychange',()=>{if(document.hidden)cancelAnimationFrame(animFrame);else drawParticles();});}

function initMotion(){
  if(window.matchMedia('(prefers-reduced-motion: reduce)').matches||!window.gsap||!window.ScrollTrigger){startFallbackMotion();return;}
  gsap.registerPlugin(ScrollTrigger);
  document.body.classList.add('gsap-ready');
  const appear=(target,trigger,from={opacity:0,y:42,filter:'blur(7px)'},options={})=>gsap.fromTo(target,from,{opacity:1,y:0,filter:'blur(0px)',duration:.86,ease:'power3.out',overwrite:'auto',scrollTrigger:{trigger,start:'top 86%',toggleActions:'play none none reverse',...options}});
  const progress=document.querySelector('.scroll-progress span');
  ScrollTrigger.create({start:0,end:'max',onUpdate:self=>gsap.set(progress,{scaleX:self.progress})});
  const intro=gsap.timeline({defaults:{ease:'power3.out'}});
  intro.from('.hero-eyebrow',{opacity:0,x:-18,duration:.62})
    .from('.hero h1',{opacity:0,y:34,duration:.78},'-=.30')
    .from('.hero p,.hero-cta',{opacity:0,y:20,duration:.55,stagger:.12},'-=.38')
    .from('.hero-caption',{opacity:0,x:18,duration:.55},'-=.42')
    .from('.page-scroll-scene .scene-orb',{opacity:0,scale:.85,duration:.6,stagger:.12},'-=.35');
  gsap.to('.hero-image',{scale:1.11,yPercent:7,ease:'none',scrollTrigger:{trigger:'.hero',start:'top top',end:'bottom top',scrub:.65}});
  gsap.to('#particles',{yPercent:18,opacity:.38,ease:'none',scrollTrigger:{trigger:'.hero',start:'top top',end:'bottom top',scrub:true}});
  gsap.from('.stat-card',{opacity:0,y:32,scale:.97,duration:.7,stagger:.11,ease:'power3.out',scrollTrigger:{trigger:'.stat-grid',start:'top 84%',toggleActions:'play none none reverse'}});
  gsap.utils.toArray('.section-heading').forEach(heading=>appear(heading,heading,{opacity:0,x:-34,filter:'blur(5px)'}));
  gsap.utils.toArray('.overview-grid,.advisory-layout,.distress-layout,.freshness-layout').forEach(layout=>gsap.from([...layout.children],{opacity:0,y:40,scale:.985,filter:'blur(7px)',duration:.82,stagger:.16,ease:'power3.out',scrollTrigger:{trigger:layout,start:'top 82%',toggleActions:'play none none reverse'}}));
  gsap.utils.toArray('.reveal').forEach(section=>{if(!section.matches('.stat-grid,.section-heading,.overview-grid,.advisory-layout,.distress-layout,.freshness-layout'))appear(section,section);});
  gsap.utils.toArray('.section-heading h2').forEach(title=>gsap.to(title,{letterSpacing:0,ease:'none',scrollTrigger:{trigger:title,start:'top 88%',end:'bottom 55%',scrub:.4}}));
  gsap.utils.toArray('.panel, .stat-card').forEach(card=>{
    card.addEventListener('mouseenter',()=>gsap.to(card,{y:-5,duration:.25,ease:'power2.out',overwrite:'auto'}));
    card.addEventListener('mouseleave',()=>gsap.to(card,{y:0,duration:.32,ease:'power2.out',overwrite:'auto'}));
  });
  ScrollTrigger.refresh();
}
window.addEventListener('load',initMotion,{once:true});
