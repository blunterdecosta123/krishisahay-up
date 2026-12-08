const cropNames = {potato:'Aloo', wheat:'Gehu', paddy:'Dhaan', mustard:'Sarson', onion:'Pyaaz'};
let availableCrops=[];
let availableDistricts=[];
function cropLabel(crop){return cropNames[crop]||availableCrops.find(item=>item.key===crop)?.label||String(crop||'').replaceAll('-',' ').replace(/\b\w/g,char=>char.toUpperCase());}
let currentAlerts=[];
let lastAdvisory=null;
let toastTimer;
const customSelectRegistry=new Map();

function inr(value){return '₹'+Math.round(value).toLocaleString('en-IN');}
function showToast(message){
  const toast=document.getElementById('toast'); toast.textContent=message; toast.classList.add('show');
  clearTimeout(toastTimer); toastTimer=setTimeout(()=>toast.classList.remove('show'),2800);
}
function renderTopAlerts(){renderAlerts('All',true);}
function renderAlerts(filter='All',top=false){
  const severity=!top?(document.getElementById('severityFilter')?.value||'all'):'all';
  const list=currentAlerts.filter(a=>{
    if(filter!=='All'&&a.district!==filter)return false;
    if(severity==='none')return false;
    if((severity==='medium'||severity==='high')&&a.severity!==severity)return false;
    return true;
  });
  const target=document.getElementById(top?'topAlerts':'alertQueue');
  target.replaceChildren();
  if(!list.length){
    const empty=document.createElement('div');empty.className='empty-state';
    empty.textContent=severity==='none'
      ?'No MSP distress alerts exist for "No alert" districts.'
      :(severity==='medium'||severity==='high')
        ?`No ${severity} severity alerts match the current district filter.`
        :'No verified alerts from the currently imported UP market records.';
    target.appendChild(empty);return;
  }
  list.slice(0,top?3:undefined).forEach(alert=>{
    const item=document.createElement('div');item.className=top?'alert-item':'queue-item';
    const dot=document.createElement('i');dot.className=`severity-dot ${alert.severity==='high'?'high':''}`;item.appendChild(dot);
    const copy=document.createElement('div');const strong=document.createElement('strong');strong.textContent=`${alert.district} · ${cropNames[alert.crop]||alert.crop}`;copy.appendChild(strong);
    const small=document.createElement('small');small.textContent=`${alert.market} · ${formatReportedAt(alert.reported_on)} · ${alert.reference_name} reference`;copy.appendChild(small);item.appendChild(copy);
    const gap=document.createElement('span');gap.className=top?'alert-value':'queue-gap';gap.textContent=`−${alert.gap_pct}%`;item.appendChild(gap);target.appendChild(item);
  });
}
let severityFilterValue='all';
function renderDistricts(){
  const selectedFilter=document.getElementById('alertFilter')?.value||'All';
  const severityEl=document.getElementById('severityFilter');
  if(severityEl)severityFilterValue=severityEl.value||'all';
  const query=(document.getElementById('districtSearch')?.value||'').trim().toLowerCase();
  const districtStats=availableDistricts.map(item=>{
    const alerts=currentAlerts.filter(a=>a.district===item.key);
    const count=alerts.length;
    const level=!count?'none':alerts.some(a=>a.severity==='high')?'high':'medium';
    return {name:item.key,count,level};
  });
  const grid=document.getElementById('districtGrid');grid.replaceChildren();
  const rank={high:2,medium:1,none:0};
  const entries=districtStats.filter(({name,level})=>{
    if(severityFilterValue!=='all'&&level!==severityFilterValue)return false;
    if(query&&!name.toLowerCase().includes(query))return false;
    return true;
  }).sort((a,b)=>(rank[b.level]-rank[a.level])||(b.count-a.count)||a.name.localeCompare(b.name));
  if(!entries.length){
    const empty=document.createElement('div');empty.className='empty-state';empty.style.gridColumn='1 / -1';
    const emptyMessages={none:'No UP districts currently have 0 alerts.',medium:'No UP districts currently have Medium alerts.',high:'No UP districts currently have High alerts.'};
    empty.textContent=emptyMessages[severityFilterValue]||'No matching UP districts found.';
    grid.appendChild(empty);return;
  }
  entries.forEach(({name,count,level})=>{
    const button=document.createElement('button');
    button.type='button';
    const tileClass=level==='none'?'low':level;
    button.className=`district-tile ${tileClass}${selectedFilter===name?' active-tile':''}`;
    button.dataset.district=name;button.title=`Filter alerts to ${name}`;
    const title=document.createElement('strong');title.textContent=name;
    const sub=document.createElement('small');sub.textContent=`${count} verified alert${count===1?'':'s'}`;
    button.appendChild(title);button.appendChild(sub);
    button.addEventListener('click',()=>{
      const filterEl=document.getElementById('alertFilter');
      const next=filterEl.value===name?'All':name;
      filterEl.value=next;
      syncCustomSelect(filterEl);
      renderAlerts(next);renderDistricts();
      document.getElementById('alertQueue').scrollIntoView({behavior:'smooth',block:'nearest'});
    });
    grid.appendChild(button);
  });
}
function renderAdvisory(){
  const cropEl=document.getElementById('crop'),districtEl=document.getElementById('district'),qtyField=document.getElementById('qty');
  const crop=cropEl.value,district=districtEl.value;
  const qty=qtyField.value?Math.max(1,Math.min(200,Number(qtyField.value)||1)):null;if(qty&&qtyField.value!==String(qty))qtyField.value=qty;
  syncCustomSelect(cropEl);syncCustomSelect(districtEl);
  document.getElementById('resultTitle').textContent=qty?`${cropLabel(crop)} · ${qty} quintal${qty===1?'':'s'}`:'No advisory yet';
  document.getElementById('resultLocation').textContent=`${district}, Uttar Pradesh`;
  const readyBadge=document.getElementById('resultReadyBadge');
  if(!lastAdvisory){
    if(readyBadge){readyBadge.classList.remove('ready');readyBadge.innerHTML='<i></i> Awaiting query';}
    document.getElementById('recommendation').textContent='Generate an advisory to check official reports';document.getElementById('recommendationText').textContent='No local sample prices or forecast are substituted.';document.getElementById('officialPricePanel').hidden=true;document.getElementById('officialSchemePanel').hidden=true;document.getElementById('guardrailNote').hidden=true;document.getElementById('procurementNote').hidden=true;
  }
  return {crop,qty,district,best:lastAdvisory?.best_mandi,rows:lastAdvisory?.ranked_mandis||[],signal:lastAdvisory?.trend};
}
async function renderTrend(crop,toast=false){
  const cropSelect=document.getElementById('trendCropSelect'),name=cropLabel(crop);
  cropSelect.value=crop;syncCustomSelect(cropSelect);
  document.querySelector('.trend-status').textContent='Loading imported history…';document.querySelector('.trend-change').textContent='N/A';document.querySelector('.trend-change').classList.remove('gain','loss');document.querySelector('.trend-change-label').textContent='3-day predicted change';document.querySelector('.trend-sub').textContent='Historical price movement is not a forecast.';
  const chartArea=document.querySelector('.chart-area'),emptyState=document.querySelector('.chart-empty'),tooltip=document.getElementById('chartTooltip');
  chartArea.classList.remove('chart-unavailable');emptyState.hidden=true;if(tooltip)tooltip.hidden=true;
  document.querySelector('.chart-line').setAttribute('d','');document.querySelector('.chart-fill').setAttribute('d','');document.querySelector('.chart-forecast-line').setAttribute('d','');document.querySelector('.chart-forecast-line').removeAttribute('marker-end');document.querySelector('.arrival-line').setAttribute('d','');
  const dotsGroup=document.querySelector('.chart-dots');if(dotsGroup)dotsGroup.replaceChildren();
  const yAxis=document.querySelector('.chart-y');if(yAxis)yAxis.replaceChildren();
  const apiBase=getApiBase();if(!apiBase){document.querySelector('.trend-status').textContent='Official history unavailable';return;}
  try{const response=await fetch(`${apiBase}/api/v1/market/history?commodity=${encodeURIComponent(crop)}`);if(!response.ok)throw new Error('history unavailable');const data=await response.json();applyTrend(data.trend,data.arrival_forecast,data.forecast_series||[],data.series||[]);drawPriceHistory(data.series||[],data.forecast_series||[]);if(toast)showToast(data.series?.length?`${data.series.length} dated official observations loaded.`:'No imported history for this crop.');}
  catch(error){document.querySelector('.trend-status').textContent='Official history unavailable';if(toast)showToast('Could not load imported price history.');}
}
function applyTrend(trend,forecast=null,forecastSeries=[],series=[]){
  document.querySelector('.trend-status').textContent=trend.label;
  const change=document.querySelector('.trend-change'),changeLabel=document.querySelector('.trend-change-label');
  const latestPrice=Number(series.at(-1)?.modal_price_inr_per_quintal);
  const projections=forecastSeries.map(item=>Number(item.modal_price_inr_per_quintal)).filter(Number.isFinite);
  if(Number.isFinite(latestPrice)&&latestPrice>0&&projections.length){
    const predictedDelta=(Math.max(...projections)-latestPrice)/latestPrice*100;
    change.textContent=`${predictedDelta>0?'+':''}${predictedDelta.toFixed(2)}%`;
    change.classList.toggle('gain',predictedDelta>0);change.classList.toggle('loss',predictedDelta<=0);
    changeLabel.textContent=`3-day predicted ${predictedDelta>0?'gain':'loss / no gain'}`;
  }else{
    change.textContent=trend.delta_pct==null?'N/A':`${trend.delta_pct>0?'+':''}${trend.delta_pct}%`;
    change.classList.remove('gain','loss');changeLabel.textContent='Historical movement';
  }
  document.querySelector('.trend-sub').textContent=forecastSeries.length?`Brown: imported official history. Green arrow: ${forecastSeries.length}-day ${forecastSeries[0].confidence}-confidence projection. The percentage above compares the best projected price with the latest official price.`:forecast?.available?`Arrival-informed signal passed the model gate, but the short forecast plot is unavailable.`:'Imported price movement only · projection appears after enough consecutive official reports.';
}
function drawPriceHistory(series,forecastSeries=[]){
  const line=document.querySelector('.chart-line'),fill=document.querySelector('.chart-fill'),forecastLine=document.querySelector('.chart-forecast-line'),chartArea=document.querySelector('.chart-area'),emptyState=document.querySelector('.chart-empty'),dotsGroup=document.querySelector('.chart-dots'),yAxis=document.querySelector('.chart-y'),tooltip=document.getElementById('chartTooltip');
  if(dotsGroup)dotsGroup.replaceChildren();if(yAxis)yAxis.replaceChildren();if(tooltip)tooltip.hidden=true;line.setAttribute('d','');fill.setAttribute('d','');forecastLine.setAttribute('d','');
  const requiredDates=10;if(series.length<requiredDates){const needed=requiredDates-series.length;document.querySelector('.trend-status').textContent=series.length?'Not enough history':'No verified history';document.querySelector('.chart-legend span').textContent=series.length?`${series.length} dated official reports · ${needed} more reporting date${needed===1?'':'s'} needed for a market-direction chart.`:'No imported Agmarknet report for this commodity in Uttar Pradesh.';chartArea.classList.add('chart-unavailable');emptyState.textContent=series.length?`Market direction will appear after ${needed} more dated official report${needed===1?'':'s'}.`:'No official history is available for this crop yet.';emptyState.hidden=false;return;}
  const forecasts=forecastSeries.filter(item=>Number.isFinite(Number(item.modal_price_inr_per_quintal))&&item.forecast_for);
  const prices=[...series.map(item=>Number(item.modal_price_inr_per_quintal)),...forecasts.map(item=>Number(item.modal_price_inr_per_quintal))],low=Math.min(...prices),high=Math.max(...prices),span=Math.max(1,high-low),mid=Math.round((high+low)/2),historyWidth=forecasts.length?420:600;
  if(yAxis){[high,mid,low].forEach(val=>{const spanEl=document.createElement('span');spanEl.textContent=inr(val);yAxis.appendChild(spanEl);});}
  const historic=series.map((item,index)=>({x:Math.round(index*historyWidth/(series.length-1)),y:Math.round(145-(Number(item.modal_price_inr_per_quintal)-low)/span*120),item,price:Number(item.modal_price_inr_per_quintal),forecast:false}));
  const projected=forecasts.map((item,index)=>({x:Math.round(historyWidth+(index+1)*(600-historyWidth)/forecasts.length),y:Math.round(145-(Number(item.modal_price_inr_per_quintal)-low)/span*120),item,price:Number(item.modal_price_inr_per_quintal),forecast:true}));
  const historicPath=`M ${historic.map(c=>`${c.x},${c.y}`).join(' L ')}`;line.setAttribute('d',historicPath);fill.setAttribute('d',`${historicPath} L ${historyWidth},165 L 0,165 Z`);
  if(projected.length){forecastLine.setAttribute('d',`M ${historic.at(-1).x},${historic.at(-1).y} L ${projected.map(c=>`${c.x},${c.y}`).join(' L ')}`);forecastLine.setAttribute('marker-end','url(#forecastArrow)');}
  if(dotsGroup){
    [...historic,...projected].forEach(c=>{
      const circle=document.createElementNS('http://www.w3.org/2000/svg','circle');
      circle.setAttribute('cx',String(c.x));circle.setAttribute('cy',String(c.y));circle.setAttribute('r',c.forecast?'4.5':'4');
      circle.setAttribute('class',`chart-dot${c.forecast?' forecast-dot':''}`);circle.setAttribute('tabindex','0');
      const showTip=()=>{if(!tooltip)return;const day=c.forecast?c.item.forecast_for:c.item.reported_on;const range=c.forecast?` · range ${inr(c.item.range_inr_per_quintal.low)}–${inr(c.item.range_inr_per_quintal.high)}/q`:'';tooltip.textContent=`${c.forecast?'Forecast':'Official report'} · ${formatReportedAt(day+'T12:00:00+05:30')}: ${inr(c.price)}/q${range}`;tooltip.style.left=`${Math.max(12,Math.min(88,(c.x/600)*100))}%`;tooltip.style.top=`${Math.max(8,(c.y/170)*100)}%`;tooltip.hidden=false;};
      const hideTip=()=>{if(tooltip)tooltip.hidden=true;};circle.addEventListener('mouseenter',showTip);circle.addEventListener('focus',showTip);circle.addEventListener('mouseleave',hideTip);circle.addEventListener('blur',hideTip);dotsGroup.appendChild(circle);
    });
  }
  document.querySelector('.chart-legend span').textContent=forecasts.length?`${series.length} dated official reports (brown) · ${forecasts.length}-day projection (green arrow)`:`${series.length} dated official reports · ${series[0].reported_on} to ${series.at(-1).reported_on}`;
}
function activateView(name){
  const titles={overview:'Overview',advisory:'Live advisory',distress:'Distress alerts',freshness:'Data freshness'};
  const crumb=document.getElementById('crumbTitle');if(crumb)crumb.textContent=titles[name]||'Overview';
  document.querySelectorAll('.nav-link').forEach(link=>link.classList.toggle('active',link.dataset.view===name));
  if(window.innerWidth<=980)setMobileSidebar(false);
  const target=document.getElementById(name);if(target)target.scrollIntoView({behavior:'smooth',block:'start'});
}
document.querySelectorAll('[data-view]').forEach(link=>link.addEventListener('click',event=>{event.preventDefault();activateView(link.dataset.view);}));
document.querySelectorAll('[data-jump]').forEach(button=>button.addEventListener('click',()=>activateView(button.dataset.jump)));
['crop','district','qty','coldStorage','ownVehicle'].forEach(id=>document.getElementById(id).addEventListener('change',()=>{lastAdvisory=null;renderAdvisory();if(id==='crop')renderTrend(document.getElementById('crop').value);}));
function getApiBase(){let apiBase=(window.KRISHISAHAY_API_BASE||'').trim().replace(/\/$/,'');if(!apiBase&&['localhost','127.0.0.1'].includes(location.hostname))apiBase='http://127.0.0.1:8000';return apiBase;}
let farmerCoordinates=null;
let districtBeforeLocation=null;
function formatReportedAt(value){return new Date(value).toLocaleDateString('en-IN',{day:'numeric',month:'short',year:'numeric',timeZone:'Asia/Kolkata'});}
function renderBackendAdvisory(data){
  const {slots,ranked_mandis:rows,best_mandi:best,trend,recommendation,msp,procurement,selling_timing:timing}=data;
  lastAdvisory=data;
  const comparisons=data.official_price_comparisons||[],localReports=data.official_market_prices||[],nearest=data.nearest_official_reports||[];
  renderOfficialMarketPrices(comparisons.length?comparisons:(localReports.length?localReports:nearest),data.official_prices_note||'',slots,!comparisons.length&&!localReports.length&&nearest.length>0);
  const readyBadge=document.getElementById('resultReadyBadge');
  if(readyBadge){
    const hasReports=Boolean(comparisons.length||localReports.length||nearest.length);
    readyBadge.classList.toggle('ready',hasReports);
    readyBadge.innerHTML=hasReports?'<i></i> Verified official report':'<i></i> Checked · no local report';
  }
  document.getElementById('resultTitle').textContent=`${slots.crop_label} · ${slots.qty_quintals} quintal${slots.qty_quintals===1?'':'s'}`;
  document.getElementById('resultLocation').textContent=`${slots.district}, Uttar Pradesh`;
  const recommendationTitle=document.getElementById('recommendation'),recommendationText=document.getElementById('recommendationText');
  if(best?.net_take_home_inr!=null){const distance=best.road_distance_km==null?'the verified route':`${best.road_distance_km} km by road`;recommendationTitle.textContent=`Best estimated net · ${best.name}`;let copy=`Official modal price ${inr(best.modal_price_inr_per_quintal)}/q × ${slots.qty_quintals} quintals = ${inr(best.gross_revenue_inr)} gross. Less ${inr(best.transport_inr)} configured transport over ${distance}: ${inr(best.net_take_home_inr)} estimated net. Reported ${formatReportedAt(best.reported_at)}; local mandi, loading and storage fees are excluded.`;if(timing?.action==='consider_wait'){copy+=` Planning signal: dated official history indicates a possible ${timing.expected_change_pct}% higher UP-wide price window in about ${timing.best_after_days} days (${inr(timing.forecast_price_inr_per_quintal)}/q). Re-check a live buyer offer before acting; this is not a guaranteed price.`;}else if(timing?.action==='storage_required'){copy+=' The model sees a possible 3-4 day higher-price window, but storage was not confirmed for this perishable crop.';}else if(timing?.action==='no_supported_reason_to_wait'){copy+=' The model found no material 3-4 day gain over the latest official price, so there is no forecast-supported reason to delay.';}recommendationText.textContent=copy;}else{recommendationTitle.textContent=rows.length?'Compare dated official reports':nearest.length?'Closest official reports outside selected radius':'No nearby official comparison available';recommendationText.textContent=recommendation.reason;}
  renderMspGuardrail(msp);
  renderProcurementGuidance(procurement);
  renderOfficialSchemes(data.official_schemes);
  applyTrend(trend,data.arrival_forecast);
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
  const icon=document.createElement('span');icon.className='guardrail-icon';icon.textContent='i';note.appendChild(icon);
  const copy=document.createElement('p');const heading=document.createElement('strong');heading.textContent=procurement.program_available?'UP paddy procurement · '+procurement.season:'UP procurement status';copy.appendChild(heading);copy.appendChild(document.createElement('br'));
  if(procurement.program_available){
    copy.append('Published regional schedule: '+procurement.regional_windows.map(window=>`${window.region}: ${formatReportedAt(window.start+'T12:00:00+05:30')}–${formatReportedAt(window.end+'T12:00:00+05:30')}`).join('; ')+`. ${Number(procurement.reported_centres).toLocaleString('en-IN')} centers were reported on ${formatReportedAt(procurement.reported_on+'T12:00:00+05:30')}; this is a dated statewide update, not a live count. `+procurement.district_center_status);
  }else copy.append(procurement.district_center_status||procurement.status);
  note.appendChild(copy);
  const link=document.createElement('a');link.href=procurement.registration_url;link.target='_blank';link.rel='noreferrer';link.textContent=procurement.program_available?'e-Mandi registration & status':'Check e-Mandi';note.appendChild(link);
  if(procurement.program_available&&procurement.policy_source_url){const source=document.createElement('a');source.href=procurement.policy_source_url;source.target='_blank';source.rel='noreferrer';source.textContent='UP policy';note.appendChild(source);}
  if(procurement.program_available&&procurement.status_source_url){const update=document.createElement('a');update.href=procurement.status_source_url;update.target='_blank';update.rel='noreferrer';update.textContent='5 Nov center update';note.appendChild(update);}
}
function renderOfficialSchemes(feed){
  const panel=document.getElementById('officialSchemePanel');panel.replaceChildren();
  if(!feed){panel.hidden=true;return;}
  panel.hidden=false;
  const heading=document.createElement('div');heading.className='official-scheme-heading';
  const title=document.createElement('div');const strong=document.createElement('strong');strong.textContent='Official UP schemes & policies';title.appendChild(strong);
  const small=document.createElement('small');small.textContent=feed.available?(feed.crop_matched?'Crop-related official entries':'Latest official scheme entries'):'Live official listing unavailable';title.appendChild(small);heading.appendChild(title);
  const source=document.createElement('a');source.href=feed.source_url||'https://agridarshan.up.gov.in/';source.target='_blank';source.rel='noreferrer';source.textContent='Official portal';heading.appendChild(source);panel.appendChild(heading);
  const notice=document.createElement('p');notice.className='official-scheme-notice';notice.textContent=feed.available?feed.notice:(feed.unavailable_reason||'The official scheme listing is currently unavailable.');panel.appendChild(notice);
  if(!feed.available)return;
  const list=document.createElement('div');list.className='official-scheme-list';(feed.schemes||[]).slice(0,5).forEach(item=>{const row=document.createElement('a');row.className='official-scheme-row';row.href=item.url||feed.source_url;row.target='_blank';row.rel='noreferrer';const name=document.createElement('strong');name.textContent=item.title;row.appendChild(name);if(item.summary){const summary=document.createElement('span');summary.textContent=item.summary;row.appendChild(summary);}list.appendChild(row);});panel.appendChild(list);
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
  const tbody=document.createElement('tbody');rows.forEach((row,index)=>{const tr=document.createElement('tr');const freshness=row.freshness==='stale'?'Stale · ':'';const distance=proximityOnly?`${row.approx_distance_km} km approx`:(row.road_distance_km==null?'Unavailable':`${row.road_distance_km} km`);const transport=proximityOnly?'Not estimated':(row.estimated_transport_inr==null?'N/A':inr(row.estimated_transport_inr));const net=proximityOnly?'Not estimated':(row.estimated_net_inr==null?'N/A':inr(row.estimated_net_inr));const values=[`${row.market} · ${row.district}`,distance,`${inr(row.modal_price_inr_per_quintal)}/q`,transport,net,freshness+formatReportedAt(row.reported_on)];values.forEach((value,column)=>{const td=document.createElement('td');td.textContent=value;if(index===0&&column===0&&row.estimated_net_inr!=null){const badge=document.createElement('span');badge.className='best-pill';badge.textContent='Best est.';td.append(' ',badge);}tr.appendChild(td);});tbody.appendChild(tr);});table.appendChild(tbody);wrap.appendChild(table);panel.appendChild(wrap);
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
  if(!('geolocation'in navigator)){status.textContent='Location is not available in this browser. Your selected district is unchanged.';return;}
  const button=document.getElementById('useLocation');button.disabled=true;status.textContent='Waiting for device location permission…';
  navigator.geolocation.getCurrentPosition(async position=>{
    const coordinates={latitude:position.coords.latitude,longitude:position.coords.longitude};
    const apiBase=getApiBase();
    try{
      if(!apiBase)throw new Error('location service unavailable');
      const endpoint=apiBase+'/api/v1/spatial/nearest-district?latitude='+coordinates.latitude+'&longitude='+coordinates.longitude;
      const response=await fetch(endpoint);
      if(!response.ok)throw new Error('district lookup failed');
      const match=await response.json();
      const districtEl=document.getElementById('district');
      if(!Array.from(districtEl.options).some(option=>option.value===match.district)){
        const option=document.createElement('option');option.value=match.district;option.textContent=match.district;districtEl.appendChild(option);
      }
      if(districtBeforeLocation===null)districtBeforeLocation=districtEl.value;
      districtEl.value=match.district;syncCustomSelect(districtEl);renderAdvisory();
      farmerCoordinates=coordinates;
      status.textContent='Location ready: '+match.district+' selected as the nearest district ('+match.distance_km+' km approx).';
      document.getElementById('clearLocation').hidden=false;
    }catch(error){
      farmerCoordinates=null;
      status.textContent='Could not match your location to a district. Your selected district is unchanged; try again or choose it manually.';
    }finally{button.disabled=false;}
  },error=>{const messages={1:'Location permission was declined. Your selected district is unchanged.',2:'Could not determine location. Your selected district is unchanged.',3:'Location request timed out. Your selected district is unchanged.'};status.textContent=messages[error.code]||'Location unavailable. Your selected district is unchanged.';button.disabled=false;},{enableHighAccuracy:false,timeout:10000,maximumAge:300000});
});
document.getElementById('clearLocation').addEventListener('click',()=>{farmerCoordinates=null;const districtEl=document.getElementById('district');if(districtBeforeLocation!==null){districtEl.value=districtBeforeLocation;syncCustomSelect(districtEl);districtBeforeLocation=null;}renderAdvisory();document.getElementById('originStatus').textContent='Optional: use your device location for this query.';document.getElementById('clearLocation').hidden=true;});
document.getElementById('runQuery').addEventListener('click',async()=>{try{const data=await requestBackendAdvisory();showToast(data?.official_price_comparisons?.length?`Loaded ${data.official_price_comparisons.length} official price observations.`:data?.recommendation?.reason||'No nearby official observation is available.');}catch(error){showToast('Could not reach the advisory service. No sample prices were substituted.');}document.getElementById('resultPanel').scrollIntoView({behavior:'smooth',block:'center'});});
document.getElementById('alertFilter').addEventListener('change',event=>{renderAlerts(event.target.value);renderDistricts();});
const districtSearchEl=document.getElementById('districtSearch');
if(districtSearchEl)districtSearchEl.addEventListener('input',renderDistricts);
const severityFilterEl=document.getElementById('severityFilter');
if(severityFilterEl)severityFilterEl.addEventListener('change',event=>{
  severityFilterValue=event.target.value||'all';
  renderDistricts();
  renderAlerts(document.getElementById('alertFilter')?.value||'All');
});
document.getElementById('trendCropSelect').addEventListener('change',event=>{const next=event.target.value;document.getElementById('crop').value=next;lastAdvisory=null;renderAdvisory();renderTrend(next,true);});
document.getElementById('syncButton').addEventListener('click',async()=>{const button=document.getElementById('syncButton');button.disabled=true;try{await refreshConsole();showToast('Feed status refreshed.');}catch(error){showToast('Could not reach market data status.');}finally{button.disabled=false;}});
document.getElementById('exportCsv').addEventListener('click',()=>{if(!currentAlerts.length){showToast('There are no verified alerts to export.');return;}const rows=[['District','Crop','Mandi','Modal price (INR/q)','Official reference (INR/q)','Gap %','Severity','Reporting date','Source'],...currentAlerts.map(a=>[a.district,a.crop,a.market,a.modal_price_inr_per_quintal,a.reference_floor_inr_per_quintal,a.gap_pct,a.severity,a.reported_on,a.source])];const csv=rows.map(row=>row.map(value=>{let text=String(value??'');if(/^[=+@\-]/.test(text))text=`'${text}`;return `"${text.replaceAll('"','""')}"`;}).join(',')).join('\n');const blob=new Blob([csv],{type:'text/csv;charset=utf-8'});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download='krishisahay-up-verified-alerts.csv';a.click();URL.revokeObjectURL(url);showToast('Verified alert summary exported.');});
document.getElementById('speakBtn').addEventListener('click',async()=>{if(!lastAdvisory?.best_mandi){showToast('A spoken price summary is unavailable without an official observation.');return;}const apiBase=getApiBase();if(!apiBase){showToast('Audio replies are not connected on this hosted preview yet.');return;}const button=document.getElementById('speakBtn');const {slots,best_mandi:best}=lastAdvisory;const netSummary=best.net_take_home_inr!=null?` अनुमानित शुद्ध रकम ${best.net_take_home_inr} रुपये है, जिसमें अनुमानित ढुलाई ${best.transport_inr} रुपये शामिल है।`:' ढुलाई और शुद्ध रकम का अनुमान अभी उपलब्ध नहीं है।';const message=`${slots.crop_label} के लिए ${best.name} की रिपोर्ट ${formatReportedAt(best.reported_at)} की है। दर्ज भाव ${best.modal_price_inr_per_quintal} रुपये प्रति क्विंटल है।${netSummary} जाने से पहले आज का खरीदार भाव और स्थानीय मंडी शुल्क पक्का करें।`;button.disabled=true;button.textContent='Generating audio…';try{const response=await fetch(`${apiBase}/api/v1/voice/synthesize`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:message,language_code:'hi-IN'})});if(!response.ok)throw new Error('audio unavailable');const blob=await response.blob();const url=URL.createObjectURL(blob);const audio=new Audio(url);audio.addEventListener('ended',()=>URL.revokeObjectURL(url),{once:true});audio.addEventListener('error',()=>{URL.revokeObjectURL(url);showToast('Could not play the audio reply.');},{once:true});await audio.play();showToast('Playing Sarvam Hindi audio reply.');}catch(error){showToast('Could not generate the audio reply.');}finally{button.disabled=false;button.textContent='Listen to the summary';}});
function populateOfficialOptions(options){
  availableCrops=Array.isArray(options.crops)?options.crops:[];availableDistricts=Array.isArray(options.districts)?options.districts:[];
  const replaceOptions=(element,items,selected,label)=>{const prior=element.value;element.replaceChildren();items.forEach(item=>{const option=document.createElement('option');option.value=item.key;option.textContent=item.label;element.appendChild(option);});element.disabled=!items.length;if(items.length)element.value=items.some(item=>item.key===prior)?prior:(items.some(item=>item.key===selected)?selected:items[0].key);};
  replaceOptions(document.getElementById('crop'),availableCrops,'potato');
  replaceOptions(document.getElementById('trendCropSelect'),availableCrops,document.getElementById('crop').value||'potato');
  replaceOptions(document.getElementById('district'),availableDistricts,'Barabanki');
  const filter=document.getElementById('alertFilter'),current=filter.value;filter.replaceChildren();const all=document.createElement('option');all.value='All';all.textContent='All districts';filter.appendChild(all);availableDistricts.forEach(item=>{const option=document.createElement('option');option.value=item.key;option.textContent=item.label;filter.appendChild(option);});filter.value=availableDistricts.some(item=>item.key===current)?current:'All';
  syncAllCustomSelects();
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
    document.getElementById('statFresh').textContent=status.fresh_percent==null?'N/A':`${status.fresh_percent}%`;
    document.getElementById('statFreshNote').textContent=`${Number(status.fresh_up_records||0).toLocaleString('en-IN')} fresh · ${Number(status.stale_up_records||0).toLocaleString('en-IN')} stale records`;
    document.getElementById('statAlerts').textContent=String(currentAlerts.length);
    document.getElementById('statQueries').textContent=signals?Number(signals.query_count||0).toLocaleString('en-IN'):'N/A';
    document.getElementById('statQueriesNote').textContent=signals?`${Number(signals.completed_query_count||0).toLocaleString('en-IN')} complete · last ${signals.days} days · no personal data stored`:'Anonymized activity data is unavailable';
    document.getElementById('alertCount').textContent=String(currentAlerts.length);
    document.getElementById('alertBasis').textContent=alertData.unavailable;
    const totalRecords=Number(status.stored_up_records||0),freshRecords=Number(status.fresh_up_records||0),staleRecords=Number(status.stale_up_records||0);
    const freshnessPercent=status.fresh_percent==null?null:Math.max(0,Math.min(100,Number(status.fresh_percent)));
    document.getElementById('freshPercent').textContent=freshnessPercent==null?'N/A':`${freshnessPercent}%`;
    const ringEl=document.querySelector('.score-ring');
    if(ringEl){
      const ringPct=freshnessPercent==null?0:(freshnessPercent>0&&freshnessPercent<2?2:freshnessPercent);
      ringEl.style.setProperty('--freshness-percent',`${ringPct}%`);
    }
    const barFillEl=document.getElementById('freshnessBarFill')||document.querySelector('.freshness-bar span');
    if(barFillEl){
      const barPct=freshnessPercent==null?0:(freshnessPercent>0&&freshnessPercent<2?2:freshnessPercent);
      barFillEl.style.width=`${barPct}%`;
    }
    const freshRecordEl=document.getElementById('freshRecordCount');
    if(freshRecordEl)freshRecordEl.textContent=freshRecords.toLocaleString('en-IN');
    document.getElementById('officialRecordCount').textContent=totalRecords.toLocaleString('en-IN');
    document.getElementById('staleRecordCount').textContent=staleRecords.toLocaleString('en-IN');
    document.getElementById('marketRecordCount').textContent=totalRecords?`${totalRecords.toLocaleString('en-IN')} official UP observations archived`:'Official feed has no imported records';
    const lastSyncText=status.last_sync?.finished_at?`Last import ${formatReportedAt(status.last_sync.finished_at)} · ${status.last_sync.status}`+(status.last_sync.message?` · ${status.last_sync.message}`:''):status.configured?'Feed configured · no successful import yet':'Feed credentials not configured';
    document.getElementById('lastSync').textContent=lastSyncText;
    const verdictEl=document.getElementById('freshnessVerdict');
    if(verdictEl){
      verdictEl.className='freshness-verdict';
      if(!totalRecords){verdictEl.textContent='Awaiting import';verdictEl.classList.add('verdict-empty');}
      else if((freshnessPercent??0)>=25){verdictEl.textContent='Healthy fresh window';verdictEl.classList.add('verdict-fresh');}
      else if(freshRecords>0){verdictEl.textContent='Mostly historical archive';verdictEl.classList.add('verdict-archive');}
      else{verdictEl.textContent='All records stale';verdictEl.classList.add('verdict-empty');}
    }
    const seenEl=document.getElementById('syncSeenCount');if(seenEl)seenEl.textContent=status.last_sync?.records_seen!=null?Number(status.last_sync.records_seen).toLocaleString('en-IN'):'—';
    const savedEl=document.getElementById('syncSavedCount');if(savedEl)savedEl.textContent=status.last_sync?.records_saved!=null?Number(status.last_sync.records_saved).toLocaleString('en-IN'):'—';
    const mktsEl=document.getElementById('syncMarketsCount');if(mktsEl)mktsEl.textContent=Number(status.stored_up_markets||0).toLocaleString('en-IN');
    const advReadyEl=document.getElementById('syncAdvisoryReady');if(advReadyEl)advReadyEl.textContent=status.advisory_ready?'Ready':'Waiting';
    const noteEl=document.getElementById('freshnessNote');if(noteEl&&status.note)noteEl.textContent=status.note;
    const badgeEl=document.getElementById('marketSourceBadge');
    if(badgeEl){
      badgeEl.classList.toggle('status-pill-ok',Boolean(totalRecords&&status.last_sync?.status==='ok'));
      badgeEl.lastChild.textContent=totalRecords?' Official feed active':' No imported records';
    }
    const sourceStateEl=document.getElementById('marketSourceState');
    if(sourceStateEl){
      sourceStateEl.textContent=totalRecords?`${totalRecords.toLocaleString('en-IN')} archived`:'Waiting for import';
      sourceStateEl.className=`source-state ${totalRecords?'state-ok':'state-muted'}`;
    }
    const dataBadge=document.getElementById('dataBadge');
    if(dataBadge)dataBadge.lastChild.textContent=status.stored_up_records?' Official UP data':' No imported data';
    document.getElementById('updatedLabel').textContent=status.last_sync?.finished_at?`Last import · ${formatReportedAt(status.last_sync.finished_at)}`:'Waiting for imported records';
    renderTopAlerts();renderAlerts(document.getElementById('alertFilter').value);renderDistricts();renderAdvisory();if(availableCrops.length)renderTrend(document.getElementById('crop').value);
  }catch(error){const dataBadge=document.getElementById('dataBadge');if(dataBadge)dataBadge.lastChild.textContent=' Backend unavailable';}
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
let transcriptExtractionVersion=0,transcriptExtractionTimer=null;
function queueTranscriptExtraction(transcript){
  clearTimeout(transcriptExtractionTimer);
  transcriptExtractionTimer=setTimeout(()=>applyTranscriptSlots(transcript),350);
}
async function applyTranscriptSlots(transcript){
  const requestVersion=++transcriptExtractionVersion;
  const apiBase=getApiBase();
  if(!apiBase)return;
  try{
    const response=await fetch(`${apiBase}/api/v1/advisory/extract-slots`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:transcript})});
    if(!response.ok)throw new Error('slot extraction unavailable');
    const {slots={}}=await response.json();
    if(requestVersion!==transcriptExtractionVersion)return;
    const updates=[];
    const setSelect=(id,value)=>{
      if(!value)return;
      const select=document.getElementById(id);
      if(!Array.from(select.options).some(option=>option.value===value))return;
      if(select.value!==value){select.value=value;select.dispatchEvent(new Event('change',{bubbles:true}));updates.push(id);}
      syncCustomSelect(select);
    };
    setSelect('crop',slots.crop);
    setSelect('district',slots.district);
    if(Number.isInteger(slots.qty_quintals)&&slots.qty_quintals>=1&&slots.qty_quintals<=200){
      const qty=document.getElementById('qty');
      if(Number(qty.value)!==slots.qty_quintals){qty.value=String(slots.qty_quintals);qty.dispatchEvent(new Event('change',{bubbles:true}));updates.push('qty');}
    }
    lastAdvisory=null;
    renderAdvisory();
    if(updates.length)voiceStatus.textContent=`Transcript ready · filled ${updates.map(field=>({crop:'crop',district:'district',qty:'quantity'})[field]).join(', ')}`;
  }catch(error){
    // The text is still retained in Farmer's words, so the farmer can edit it
    // and choose fields manually if the official option service is offline.
    if(requestVersion===transcriptExtractionVersion)voiceStatus.textContent='Transcript ready · check crop, quantity and district';
  }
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
      if(payload.event==='transcript.partial'&&transcript){const currentTranscript=voiceTranscript+transcript;document.getElementById('queryText').value=currentTranscript;voiceStatus.textContent='Listening · filling recognised crop, quantity and district…';queueTranscriptExtraction(currentTranscript);}
      if(payload.event==='transcript.final'&&transcript){clearTimeout(transcriptExtractionTimer);voiceTranscript+=transcript+' ';document.getElementById('queryText').value=voiceTranscript.trim();voiceStatus.textContent='Transcript ready · extracting crop, quantity and district…';applyTranscriptSlots(voiceTranscript);showToast('Transcript ready. Checking crop, quantity and district.');}
      if(payload.event==='error'){const message=payload.message||'Speech service failed. Type the query instead.';stopVoiceCapture(message,false);showToast(message);}
      if(payload.event==='session.end')stopVoiceCapture('Transcription complete. You can edit the text before continuing.',false);
    };
    voiceSocket.onerror=()=>{stopVoiceCapture('Could not connect to speech service. Check configuration or type the query.',false);showToast('Could not connect to speech service. Type the query instead.');};
    voiceSocket.onclose=event=>{if(voiceSocket)stopVoiceCapture(event.code===1000?'Transcription stopped.':'Voice service connection closed. Type the query instead.',false);};
  }catch(error){stopVoiceCapture(error.name==='NotAllowedError'?'Microphone access is blocked. Allow microphone access for this site, or type the query.':'Microphone could not start. Check your device permissions, or type the query.',false);showToast(voiceStatus.textContent);}
}
voiceButton.addEventListener('click',()=>{if(voiceButton.classList.contains('listening'))stopVoiceCapture('Microphone stopped. You can edit the transcript.');else startVoiceCapture();});
const queryText=document.getElementById('queryText');
queryText.addEventListener('input',()=>{
  const typedText=queryText.value.trim();
  clearTimeout(transcriptExtractionTimer);
  if(!typedText){transcriptExtractionVersion+=1;return;}
  voiceStatus.textContent='Reading typed request · filling recognised crop, quantity and district…';
  queueTranscriptExtraction(typedText);
});

['crop','district','alertFilter','severityFilter','trendCropSelect'].forEach(id=>enhanceSelect(document.getElementById(id)));
renderTopAlerts();renderAlerts();renderDistricts();renderAdvisory();refreshConsole();

function startFallbackMotion(){document.querySelectorAll('.reveal').forEach(element=>element.classList.add('visible'));}

const navObserver=new IntersectionObserver(entries=>entries.forEach(entry=>{if(entry.isIntersecting){const id=entry.target.id;if(['overview','advisory','distress','freshness'].includes(id)){document.querySelectorAll('.nav-link').forEach(link=>link.classList.toggle('active',link.dataset.view===id));const crumb=document.getElementById('crumbTitle');if(crumb)crumb.textContent=({overview:'Overview',advisory:'Live advisory',distress:'Distress alerts',freshness:'Data freshness'})[id];}}}),{rootMargin:'-25% 0px -65% 0px'});
['overview','advisory','distress','freshness'].forEach(id=>navObserver.observe(document.getElementById(id)));

const canvas=document.getElementById('particles');const ctx=canvas.getContext('2d');let particles=[];let animFrame;
function resizeParticles(){const rect=canvas.getBoundingClientRect(),dpr=Math.min(window.devicePixelRatio||1,2);canvas.width=rect.width*dpr;canvas.height=rect.height*dpr;ctx.setTransform(dpr,0,0,dpr,0,0);particles=Array.from({length:38},()=>({x:Math.random()*rect.width,y:Math.random()*rect.height,r:Math.random()*1.6+.35,v:Math.random()*.23+.05,a:Math.random()*.42+.1,phase:Math.random()*Math.PI*2}));}
function drawParticles(){const rect=canvas.getBoundingClientRect();ctx.clearRect(0,0,rect.width,rect.height);particles.forEach(p=>{p.y-=p.v;p.x+=Math.sin(p.phase+=.009)*.13;if(p.y<-4){p.y=rect.height+4;p.x=Math.random()*rect.width;}ctx.beginPath();ctx.arc(p.x,p.y,p.r,0,Math.PI*2);ctx.fillStyle=`rgba(220,238,202,${p.a})`;ctx.fill();});animFrame=requestAnimationFrame(drawParticles);}
if(ctx){resizeParticles();drawParticles();window.addEventListener('resize',resizeParticles);document.addEventListener('visibilitychange',()=>{if(document.hidden)cancelAnimationFrame(animFrame);else drawParticles();});}

function initMotion(){startFallbackMotion();}
window.addEventListener('load',initMotion,{once:true});

const sidebarEl=document.getElementById('sidebar');
const sidebarToggle=document.getElementById('sidebarToggle');
const sidebarCloseBtn=document.getElementById('sidebarCloseBtn');
const sidebarBackdrop=document.getElementById('sidebarBackdrop');
const SIDEBAR_STORAGE_KEY='krishisahay_sidebar_collapsed';

function isMobileViewport(){return window.innerWidth<=980;}
function syncSidebarToggleState(){
  if(!sidebarToggle)return;
  const open=isMobileViewport()?document.body.classList.contains('sidebar-mobile-open'):!document.body.classList.contains('sidebar-collapsed');
  sidebarToggle.setAttribute('aria-expanded',String(open));
  sidebarToggle.title=open?'Close sidebar':'Open sidebar';
}
function setMobileSidebar(open){
  document.body.classList.toggle('sidebar-mobile-open',Boolean(open));
  if(sidebarBackdrop)sidebarBackdrop.classList.toggle('visible',Boolean(open));
  syncSidebarToggleState();
}
function setDesktopSidebarCollapsed(collapsed){
  document.body.classList.toggle('sidebar-collapsed',Boolean(collapsed));
  try{localStorage.setItem(SIDEBAR_STORAGE_KEY,collapsed?'1':'0');}catch{}
  syncSidebarToggleState();
}
function toggleSidebar(){
  if(isMobileViewport()){
    setMobileSidebar(!document.body.classList.contains('sidebar-mobile-open'));
  }else{
    setDesktopSidebarCollapsed(!document.body.classList.contains('sidebar-collapsed'));
  }
}
if(sidebarToggle)sidebarToggle.addEventListener('click',toggleSidebar);
if(sidebarCloseBtn)sidebarCloseBtn.addEventListener('click',()=>{if(isMobileViewport())setMobileSidebar(false);else setDesktopSidebarCollapsed(true);});
if(sidebarBackdrop)sidebarBackdrop.addEventListener('click',()=>setMobileSidebar(false));
document.addEventListener('keydown',event=>{if(event.key==='Escape'&&isMobileViewport()&&document.body.classList.contains('sidebar-mobile-open'))setMobileSidebar(false);});
window.addEventListener('resize',()=>{if(!isMobileViewport()&&document.body.classList.contains('sidebar-mobile-open'))setMobileSidebar(false);syncSidebarToggleState();});
try{if(localStorage.getItem(SIDEBAR_STORAGE_KEY)==='1')document.body.classList.add('sidebar-collapsed');}catch{}
syncSidebarToggleState();

const scrollProgressBar=document.querySelector('.scroll-progress span');
function updateScrollProgress(){
  if(!scrollProgressBar)return;
  const doc=document.documentElement;
  const scrollable=Math.max(1,doc.scrollHeight-window.innerHeight);
  const ratio=Math.max(0,Math.min(1,window.scrollY/scrollable));
  scrollProgressBar.style.transform=`scaleX(${ratio})`;
}
window.addEventListener('scroll',updateScrollProgress,{passive:true});
updateScrollProgress();

const qtyInputEl=document.getElementById('qty');
if(qtyInputEl){
  qtyInputEl.addEventListener('input',()=>{
    const digits=qtyInputEl.value.replace(/\D+/g,'');
    if(qtyInputEl.value!==digits)qtyInputEl.value=digits;
  });
}

function closeAllCustomSelects(except=null){
  customSelectRegistry.forEach(({wrapper,trigger,menu})=>{
    if(wrapper===except)return;
    wrapper.classList.remove('open');
    menu.hidden=true;
    trigger.setAttribute('aria-expanded','false');
    wrapper.closest('.panel')?.classList.remove('has-open-select');
  });
}
function syncCustomSelect(selectEl){
  const entry=customSelectRegistry.get(selectEl);
  if(!entry)return;
  const {wrapper,trigger,labelSpan,searchInput,listEl,menu}=entry;
  trigger.disabled=selectEl.disabled;
  const selectedOpt=selectEl.options[selectEl.selectedIndex];
  labelSpan.textContent=selectedOpt?selectedOpt.textContent:'Select option';
  const options=Array.from(selectEl.options);
  searchInput.hidden=options.length<=8;
  const query=(searchInput.value||'').trim().toLowerCase();
  listEl.replaceChildren();
  const filtered=options.filter(opt=>!query||opt.textContent.toLowerCase().includes(query));
  if(!filtered.length){
    const empty=document.createElement('li');
    empty.className='custom-select-empty';
    empty.textContent='No matching option';
    listEl.appendChild(empty);
    return;
  }
  filtered.forEach(opt=>{
    const li=document.createElement('li');
    const btn=document.createElement('button');
    btn.type='button';
    const isSelected=opt.value===selectEl.value;
    btn.className=`custom-select-option${isSelected?' selected':''}`;
    btn.setAttribute('role','option');
    btn.setAttribute('aria-selected',String(isSelected));
    const text=document.createElement('span');text.textContent=opt.textContent;btn.appendChild(text);
    if(isSelected){
      const dot=document.createElement('i');dot.className='option-check';dot.textContent='✓';btn.appendChild(dot);
    }
    btn.addEventListener('click',()=>{
      if(selectEl.value!==opt.value){
        selectEl.value=opt.value;
        selectEl.dispatchEvent(new Event('change',{bubbles:true}));
      }
      searchInput.value='';
      syncCustomSelect(selectEl);
      closeAllCustomSelects();
      trigger.focus();
    });
    li.appendChild(btn);
    listEl.appendChild(li);
  });
  if(!menu.hidden){
    const activeBtn=listEl.querySelector('.custom-select-option.selected');
    if(activeBtn)listEl.scrollTop=Math.max(0,activeBtn.offsetTop-listEl.clientHeight/2);
  }
}
function syncAllCustomSelects(){
  customSelectRegistry.forEach((_,selectEl)=>syncCustomSelect(selectEl));
}
function enhanceSelect(selectEl){
  if(!selectEl||customSelectRegistry.has(selectEl))return;
  const wrapper=document.createElement('div');
  wrapper.className='custom-select';
  selectEl.parentNode.insertBefore(wrapper,selectEl);
  wrapper.appendChild(selectEl);
  selectEl.classList.add('native-select-hidden');
  selectEl.tabIndex=-1;
  selectEl.setAttribute('aria-hidden','true');

  const trigger=document.createElement('button');
  trigger.type='button';
  trigger.className='custom-select-btn';
  trigger.setAttribute('aria-haspopup','listbox');
  trigger.setAttribute('aria-expanded','false');
  const labelSpan=document.createElement('span');
  labelSpan.className='custom-select-label';
  const chevron=document.createElementNS('http://www.w3.org/2000/svg','svg');
  chevron.setAttribute('viewBox','0 0 20 20');
  chevron.setAttribute('fill','none');
  chevron.setAttribute('aria-hidden','true');
  chevron.setAttribute('class','custom-select-chevron');
  const path=document.createElementNS('http://www.w3.org/2000/svg','path');
  path.setAttribute('d','M5.5 7.5L10 12L14.5 7.5');
  path.setAttribute('stroke','currentColor');
  path.setAttribute('stroke-width','1.8');
  path.setAttribute('stroke-linecap','round');
  path.setAttribute('stroke-linejoin','round');
  chevron.appendChild(path);
  trigger.appendChild(labelSpan);
  trigger.appendChild(chevron);

  const menu=document.createElement('div');
  menu.className='custom-select-menu';
  menu.hidden=true;
  const searchInput=document.createElement('input');
  searchInput.type='search';
  searchInput.className='custom-select-search';
  searchInput.placeholder='Search...';
  searchInput.setAttribute('aria-label','Filter options');
  const listEl=document.createElement('ul');
  listEl.className='custom-select-list';
  listEl.setAttribute('role','listbox');
  menu.appendChild(searchInput);
  menu.appendChild(listEl);

  wrapper.appendChild(trigger);
  wrapper.appendChild(menu);

  customSelectRegistry.set(selectEl,{wrapper,trigger,labelSpan,searchInput,listEl,menu});

  trigger.addEventListener('click',event=>{
    event.stopPropagation();
    if(selectEl.disabled)return;
    const willOpen=menu.hidden;
    closeAllCustomSelects(wrapper);
    if(willOpen){
      searchInput.value='';
      syncCustomSelect(selectEl);
      menu.hidden=false;
      wrapper.classList.add('open');
      trigger.setAttribute('aria-expanded','true');
      wrapper.closest('.panel')?.classList.add('has-open-select');
      const activeBtn=listEl.querySelector('.custom-select-option.selected');
      if(activeBtn)listEl.scrollTop=Math.max(0,activeBtn.offsetTop-listEl.clientHeight/2);
      if(!searchInput.hidden)searchInput.focus();
    }else{
      closeAllCustomSelects();
    }
  });
  searchInput.addEventListener('input',()=>syncCustomSelect(selectEl));
  searchInput.addEventListener('click',event=>event.stopPropagation());
  menu.addEventListener('keydown',event=>{
    if(event.key==='Escape'){closeAllCustomSelects();trigger.focus();}
  });
  selectEl.addEventListener('change',()=>syncCustomSelect(selectEl));
  syncCustomSelect(selectEl);
}
document.addEventListener('click',()=>closeAllCustomSelects());
document.addEventListener('keydown',event=>{if(event.key==='Escape')closeAllCustomSelects();});
