const mandiData = {
  potato: [
    {name:'Dubagga, Lucknow', district:'Lucknow', distance:32, rate:710, arrival:'2 Dec', arrivals:184},
    {name:'Barabanki Mandi', district:'Barabanki', distance:4, rate:520, arrival:'2 Dec', arrivals:236},
    {name:'Kannauj Mandi', district:'Kannauj', distance:48, rate:680, arrival:'1 Dec', arrivals:162},
    {name:'Varanasi Mandi', district:'Varanasi', distance:58, rate:640, arrival:'2 Dec', arrivals:194},
    {name:'Prayagraj Mandi', district:'Prayagraj', distance:60, rate:665, arrival:'30 Nov', arrivals:210}
  ],
  wheat: [
    {name:'Barabanki Mandi', district:'Barabanki', distance:4, rate:2480, arrival:'2 Dec', arrivals:122},
    {name:'Dubagga, Lucknow', district:'Lucknow', distance:32, rate:2540, arrival:'2 Dec', arrivals:146},
    {name:'Kannauj Mandi', district:'Kannauj', distance:48, rate:2510, arrival:'1 Dec', arrivals:134},
    {name:'Varanasi Mandi', district:'Varanasi', distance:58, rate:2490, arrival:'2 Dec', arrivals:118},
    {name:'Prayagraj Mandi', district:'Prayagraj', distance:60, rate:2560, arrival:'30 Nov', arrivals:151}
  ],
  paddy: [
    {name:'Varanasi Mandi', district:'Varanasi', distance:8, rate:2310, arrival:'2 Dec', arrivals:172},
    {name:'Barabanki Mandi', district:'Barabanki', distance:51, rate:2280, arrival:'2 Dec', arrivals:165},
    {name:'Prayagraj Mandi', district:'Prayagraj', distance:55, rate:2340, arrival:'1 Dec', arrivals:141},
    {name:'Dubagga, Lucknow', district:'Lucknow', distance:60, rate:2290, arrival:'2 Dec', arrivals:184}
  ],
  mustard: [
    {name:'Kannauj Mandi', district:'Kannauj', distance:7, rate:5840, arrival:'2 Dec', arrivals:62},
    {name:'Dubagga, Lucknow', district:'Lucknow', distance:48, rate:5790, arrival:'2 Dec', arrivals:71},
    {name:'Barabanki Mandi', district:'Barabanki', distance:49, rate:5720, arrival:'1 Dec', arrivals:69},
    {name:'Prayagraj Mandi', district:'Prayagraj', distance:59, rate:5880, arrival:'30 Nov', arrivals:58}
  ],
  onion: [
    {name:'Kannauj Mandi', district:'Kannauj', distance:7, rate:1420, arrival:'2 Dec', arrivals:98},
    {name:'Dubagga, Lucknow', district:'Lucknow', distance:48, rate:1530, arrival:'2 Dec', arrivals:112},
    {name:'Barabanki Mandi', district:'Barabanki', distance:49, rate:1390, arrival:'1 Dec', arrivals:104},
    {name:'Varanasi Mandi', district:'Varanasi', distance:57, rate:1490, arrival:'2 Dec', arrivals:91}
  ]
};

const cropNames = {potato:'Aloo', wheat:'Gehu', paddy:'Dhaan', mustard:'Sarson', onion:'Pyaaz'};
const perishable = new Set(['potato','onion']);
const nonMsp = new Set(['potato','onion']);
const trendSignals = {
  potato:{label:'Slightly softening',direction:'falling',delta:-2.4,arrivals:'+18%'},
  wheat:{label:'Stable',direction:'stable',delta:0.8,arrivals:'+3%'},
  paddy:{label:'Stable',direction:'stable',delta:1.2,arrivals:'+5%'},
  mustard:{label:'Firming',direction:'rising',delta:5.6,arrivals:'−4%'},
  onion:{label:'Softening',direction:'falling',delta:-3.1,arrivals:'+14%'}
};
const alerts = [
  {district:'Barabanki', crop:'Potato', mandi:'Barabanki Mandi', price:520, floor:590, gap:11.9, severity:'High', date:'2 Dec 2026'},
  {district:'Kannauj', crop:'Potato', mandi:'Kannauj Mandi', price:550, floor:600, gap:8.3, severity:'High', date:'1 Dec 2026'},
  {district:'Lucknow', crop:'Wheat', mandi:'Dubagga Mandi', price:2480, floor:2530, gap:2.0, severity:'Medium', date:'2 Dec 2026'},
  {district:'Varanasi', crop:'Onion', mandi:'Varanasi Mandi', price:1360, floor:1450, gap:6.2, severity:'Medium', date:'2 Dec 2026'}
];
const districtTiles = [
  ['Barabanki','high',1],['Lucknow','medium',1],['Kannauj','high',1],['Varanasi','medium',1],['Prayagraj','low',0]
];
let toastTimer;

function inr(value){return '₹'+Math.round(value).toLocaleString('en-IN');}
function transportCost(qty, km, ownVehicle){
  if(ownVehicle) return Math.round(150 + km * 8);
  if(qty <= 10) return Math.round(350 + km * 14);
  if(qty <= 25) return Math.round(750 + km * 20);
  return Math.round(1300 + km * 32);
}
function estimateNet(row, qty, crop, ownVehicle){
  const gross = row.rate * qty;
  const transport = transportCost(qty,row.distance,ownVehicle);
  const handling = gross * .01 + qty * 5;
  const spoilage = perishable.has(crop) && !document.getElementById('coldStorage').checked ? gross * .012 : 0;
  return Math.round(gross - transport - handling - spoilage);
}
function reportStatus(arrival){
  const [day,month]=arrival.split(' ');
  const recordDate=new Date(`${month} ${day}, 2026 13:00:00 GMT+0530`);
  const snapshot=new Date('Dec 3, 2026 11:00:00 GMT+0530');
  return (snapshot-recordDate)>48*60*60*1000?'stale':'fresh';
}
function showToast(message){
  const toast=document.getElementById('toast'); toast.textContent=message; toast.classList.add('show');
  clearTimeout(toastTimer); toastTimer=setTimeout(()=>toast.classList.remove('show'),2800);
}
function renderTopAlerts(){
  document.getElementById('topAlerts').innerHTML=alerts.slice(0,3).map(a=>`<div class="alert-item"><i class="severity-dot ${a.severity==='High'?'high':''}"></i><div><strong>${a.district} · ${a.crop}</strong><small>${a.mandi} · sample floor ${inr(a.floor)}/q</small></div><span class="alert-value">−${a.gap}%</span></div>`).join('');
}
function renderAlerts(filter='All'){
  const list=alerts.filter(a=>filter==='All'||a.district===filter);
  document.getElementById('alertQueue').innerHTML=list.length?list.map(a=>`<div class="queue-item"><i class="severity-dot ${a.severity==='High'?'high':''}"></i><div><strong>${a.district} · ${a.crop} <span class="severity-label">${a.severity}</span></strong><small>${a.mandi} · ${a.date} · sample floor ${inr(a.floor)}/q</small></div><span class="queue-gap">−${a.gap}%</span></div>`).join(''):'<div class="empty-state">No sample alerts for this district.</div>';
}
function renderDistricts(){
  document.getElementById('districtGrid').innerHTML=districtTiles.map(([name,level,count])=>`<button class="district-tile ${level}" data-district="${name}" title="Filter to ${name}"><strong>${name}</strong><small>${count} signal${count===1?'':'s'}</small></button>`).join('');
  document.querySelectorAll('.district-tile').forEach(button=>button.addEventListener('click',()=>{const district=button.dataset.district;document.getElementById('alertFilter').value=[...document.getElementById('alertFilter').options].some(o=>o.value===district||o.text===district)?district:'All';renderAlerts(document.getElementById('alertFilter').value);document.getElementById('alertQueue').scrollIntoView({behavior:'smooth',block:'center'});}));
}

function renderAdvisory(){
  const crop=document.getElementById('crop').value;
  const district=document.getElementById('district').value;
  const qtyField=document.getElementById('qty');
  const qty=Math.max(1,Math.min(200,Number(qtyField.value)||1));
  if(qtyField.value!==String(qty))qtyField.value=qty;
  const own=document.getElementById('ownVehicle').checked;
  const rows=mandiData[crop].map(row=>({...row,net:estimateNet(row,qty,crop,own),transport:transportCost(qty,row.distance,own)})).sort((a,b)=>b.net-a.net);
  const best=rows[0];
  const signal=trendSignals[crop];
  const hasStorage=document.getElementById('coldStorage').checked;
  const sell=signal.direction==='falling'||(perishable.has(crop)&&!hasStorage);
  const hold=signal.direction==='rising'&&signal.delta>5&&(!perishable.has(crop)||hasStorage);
  document.getElementById('resultTitle').textContent=`${cropNames[crop]} · ${qty} quintal${qty===1?'':'s'}`;
  document.getElementById('resultLocation').textContent=`${district}, Uttar Pradesh`;
  document.getElementById('recommendation').textContent=sell?`Sample rule: sell today at ${best.name.split(',')[0]}`:hold?'Sample rule: consider holding 4–7 days':'Compare offers at '+best.name.split(',')[0];
  document.getElementById('recommendationText').textContent=sell?`${signal.label} arrival estimate${perishable.has(crop)&&!hasStorage?' and no cold storage selected':''}. Verify the reporting date and current offer before deciding.`:hold?`${signal.label} sample trend is above 5%. Check storage costs and the break-even point before deciding.`:'Review the sample mandi ranking and verify the latest reporting date before making a sale decision.';
  const body=document.getElementById('mandiRows');
  body.innerHTML=rows.slice(0,4).map((r,i)=>{const status=reportStatus(r.arrival);return `<tr><td>${r.name}${i===0?'<span class="best-pill">Best net</span>':''}</td><td>${r.distance} km</td><td>${inr(r.rate)}/q</td><td>${inr(r.transport)}</td><td>${inr(r.net)}</td><td><span class="report-date ${status}">${status==='stale'?'Stale · ':''}${r.arrival} 2026</span></td></tr>`;}).join('');
  const note=document.getElementById('guardrailNote');
  if(nonMsp.has(crop)){
    note.innerHTML='<span class="guardrail-icon">✓</span><p><strong>Non-MSP crop</strong><br />Central MSP does not apply to this crop. UP storage and intervention links are not connected in this demo.</p><a href="https://upmandiparishad.upsdc.gov.in/" target="_blank" rel="noreferrer">UP Mandi Parishad</a>';
  }else{
    note.innerHTML='<span class="guardrail-icon">✓</span><p><strong>MSP eligible crop</strong><br />This crop is in the central MSP category. The official rate and e-Kharid window must be verified from current CACP / UP sources.</p><a href="https://fcs.up.gov.in/" target="_blank" rel="noreferrer">UP FCS portal</a>';
  }
  return {crop,qty,district,best,rows,signal,sell,hold};
}
function renderTrend(crop,toast=false){
  const signal=trendSignals[crop];
  const names={potato:'Potato',wheat:'Wheat',paddy:'Paddy',mustard:'Mustard',onion:'Onion'};
  const button=document.getElementById('trendCropBtn');
  button.dataset.crop=crop;button.setAttribute('aria-label',`Selected crop: ${names[crop]}`);button.innerHTML=`${names[crop]} <span>⌄</span>`;
  document.querySelector('.trend-status').textContent=signal.label;
  document.querySelector('.trend-change').innerHTML=`${signal.delta>0?'+':''}${signal.delta}% <span>est.</span>`;
  document.querySelector('.trend-sub').textContent=`Next 7 days · arrivals ${signal.arrivals} · illustrative demo signal`;
  const avg=mandiData[crop].reduce((sum,row)=>sum+row.rate,0)/mandiData[crop].length;
  const labels=[1.08,1.025,.97,.915].map(mult=>`₹${Math.round(avg*mult/10)*10}`);
  document.querySelectorAll('.chart-y span').forEach((el,i)=>el.textContent=labels[i]);
  const falling='M0,42 C48,30 50,68 100,58 S160,54 200,72 S255,52 300,79 S360,75 400,96 S455,82 500,112 S555,104 600,122';
  const stable='M0,82 C50,74 60,92 110,82 S165,76 220,84 S270,91 320,82 S380,75 430,83 S500,90 550,82 S580,80 600,83';
  const rising='M0,124 C48,120 56,98 106,107 S164,105 210,86 S260,89 310,69 S365,75 410,60 S465,53 510,44 S565,52 600,31';
  const d=signal.direction==='falling'?falling:signal.direction==='rising'?rising:stable;
  document.querySelector('.chart-line').setAttribute('d',d);
  document.querySelector('.chart-fill').setAttribute('d',`${d} L600,170 L0,170Z`);
  document.querySelector('.chart-point').setAttribute('cy',signal.direction==='falling'?'122':signal.direction==='rising'?'31':'83');
  if(toast)showToast(`${names[crop]} trend preview · illustrative demo signal`);
}
function useSample(kind){
  const choices={potato:{crop:'potato',qty:40,district:'Barabanki',text:'Hamare paas 40 quintal aloo hai Barabanki mein, aaj bechein ya rukein?'},wheat:{crop:'wheat',qty:18,district:'Lucknow',text:'18 quintal gehu Lucknow ke paas hai, mandi aur MSP ke baare mein bataiye.'},onion:{crop:'onion',qty:12,district:'Kannauj',text:'Kannauj mein 12 quintal pyaaz hai, paas ki mandi ka bhav aur bachat batao.'}};
  const choice=choices[kind];document.getElementById('crop').value=choice.crop;document.getElementById('qty').value=choice.qty;document.getElementById('district').value=choice.district;document.getElementById('queryText').value=choice.text;
  document.querySelectorAll('.sample-chip').forEach(b=>b.classList.toggle('selected',b.dataset.sample===kind));renderAdvisory();
}

function activateView(name){
  const titles={overview:'Overview',advisory:'Live advisory',distress:'Distress alerts',freshness:'Data freshness'};
  document.getElementById('crumbTitle').textContent=titles[name]||'Overview';
  document.querySelectorAll('.nav-link').forEach(link=>link.classList.toggle('active',link.dataset.view===name));
  const target=document.getElementById(name);if(target)target.scrollIntoView({behavior:'smooth',block:'start'});
}
document.querySelectorAll('[data-view]').forEach(link=>link.addEventListener('click',event=>{event.preventDefault();activateView(link.dataset.view);}));
document.querySelectorAll('[data-jump]').forEach(button=>button.addEventListener('click',()=>activateView(button.dataset.jump)));
document.querySelectorAll('.sample-chip').forEach(button=>button.addEventListener('click',()=>useSample(button.dataset.sample)));
['crop','district','qty','coldStorage','ownVehicle'].forEach(id=>document.getElementById(id).addEventListener('change',renderAdvisory));
document.getElementById('runQuery').addEventListener('click',()=>{const result=renderAdvisory();showToast(`Advisory preview ready for ${result.district}. Sample prices only.`);document.getElementById('resultPanel').scrollIntoView({behavior:'smooth',block:'center'});});
document.getElementById('alertFilter').addEventListener('change',event=>renderAlerts(event.target.value));
document.getElementById('trendCropBtn').addEventListener('click',()=>{const crops=['potato','wheat','paddy','mustard','onion'];const current=document.getElementById('trendCropBtn').dataset.crop||'potato';renderTrend(crops[(crops.indexOf(current)+1)%crops.length],true);});
document.getElementById('syncButton').addEventListener('click',()=>{const now=new Intl.DateTimeFormat('en-IN',{dateStyle:'medium',timeStyle:'short',timeZone:'Asia/Kolkata'}).format(new Date());document.getElementById('lastSync').textContent=`Last demo sync · ${now} IST`;showToast('Demo sync complete. Government feeds are not connected.');});
document.getElementById('exportCsv').addEventListener('click',()=>{const rows=[['District','Crop','Mandi','Sample modal price (INR/q)','Sample cost floor (INR/q)','Gap %','Severity','Reporting date'],...alerts.map(a=>[a.district,a.crop,a.mandi,a.price,a.floor,a.gap,a.severity,a.date])];const csv=rows.map(row=>row.map(value=>`"${String(value).replaceAll('"','""')}"`).join(',')).join('\n');const blob=new Blob([csv],{type:'text/csv;charset=utf-8'});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download='krishisahay-up-demo-alerts.csv';a.click();URL.revokeObjectURL(url);showToast('UP demo alert summary exported.');});
document.getElementById('speakBtn').addEventListener('click',()=>{if(!('speechSynthesis'in window)){showToast('Spoken playback is not available in this browser.');return;}const {crop,qty,district,best}=renderAdvisory();const message=`Demo advisory for ${qty} quintals of ${cropNames[crop]} near ${district}. The sample ranking shows ${best.name} with an estimated take home of ${Math.round(best.net).toLocaleString('en-IN')} rupees. Please verify the latest market report date before deciding.`;const utterance=new SpeechSynthesisUtterance(message);utterance.lang='hi-IN';window.speechSynthesis.cancel();window.speechSynthesis.speak(utterance);});
const voiceButton=document.getElementById('voiceBtn');
voiceButton.addEventListener('click',()=>{
  const Recognition=window.SpeechRecognition||window.webkitSpeechRecognition;
  if(!Recognition){showToast('Voice capture needs a browser with speech recognition. You can type the sample query.');return;}
  const recognition=new Recognition();recognition.lang='hi-IN';recognition.interimResults=false;recognition.maxAlternatives=1;
  voiceButton.classList.add('listening');voiceButton.setAttribute('aria-label','Listening');
  recognition.onresult=event=>{const transcript=event.results[0][0].transcript;document.getElementById('queryText').value=transcript;const lower=transcript.toLowerCase();if(/gehu|wheat|गेहूं/.test(lower))document.getElementById('crop').value='wheat';else if(/dhaan|paddy|धान/.test(lower))document.getElementById('crop').value='paddy';else if(/sarson|mustard|सरसों/.test(lower))document.getElementById('crop').value='mustard';else if(/pyaaz|onion|प्याज/.test(lower))document.getElementById('crop').value='onion';else if(/aloo|potato|आलू/.test(lower))document.getElementById('crop').value='potato';const qtyMatch=lower.match(/\b(\d{1,3})\s*(?:quintal|q|क्विंटल)/);if(qtyMatch)document.getElementById('qty').value=qtyMatch[1];['Barabanki','Lucknow','Kannauj','Varanasi','Prayagraj'].forEach(d=>{if(lower.includes(d.toLowerCase()))document.getElementById('district').value=d;});renderAdvisory();showToast('Voice query captured. Check the extracted fields.');};
  recognition.onerror=event=>{const messages={'not-allowed':'Microphone access is blocked for this browser. Check its site microphone setting, or type the query.','service-not-allowed':'This browser’s speech service is unavailable. Type the query or choose a sample.','audio-capture':'No working microphone was detected. Check the selected input, or type the query.','network':'Speech recognition could not reach its speech service. Check the internet connection, or type the query.','no-speech':'No speech was detected. Try again closer to the microphone, or type the query.','aborted':'Voice capture stopped. Try again, or type the query.'};showToast(messages[event.error]||`Voice capture failed (${event.error||'unknown error'}). Type the query or choose a sample.`);};
  recognition.onend=()=>{voiceButton.classList.remove('listening');voiceButton.setAttribute('aria-label','Use microphone');};
  try{recognition.start();}catch(error){voiceButton.classList.remove('listening');voiceButton.setAttribute('aria-label','Use microphone');showToast('Voice capture could not start. Try again or type the query.');}
});

renderTopAlerts();renderAlerts();renderDistricts();renderAdvisory();renderTrend('potato');

const revealObserver=new IntersectionObserver(entries=>entries.forEach(entry=>{if(entry.isIntersecting){entry.target.classList.add('visible');revealObserver.unobserve(entry.target);}}),{threshold:.08});
document.querySelectorAll('.reveal').forEach(element=>revealObserver.observe(element));

const navObserver=new IntersectionObserver(entries=>entries.forEach(entry=>{if(entry.isIntersecting){const id=entry.target.id;if(['overview','advisory','distress','freshness'].includes(id)){document.querySelectorAll('.nav-link').forEach(link=>link.classList.toggle('active',link.dataset.view===id));document.getElementById('crumbTitle').textContent=({overview:'Overview',advisory:'Live advisory',distress:'Distress alerts',freshness:'Data freshness'})[id];}}}),{rootMargin:'-25% 0px -65% 0px'});
['overview','advisory','distress','freshness'].forEach(id=>navObserver.observe(document.getElementById(id)));

const canvas=document.getElementById('particles');const ctx=canvas.getContext('2d');let particles=[];let animFrame;
function resizeParticles(){const rect=canvas.getBoundingClientRect(),dpr=Math.min(window.devicePixelRatio||1,2);canvas.width=rect.width*dpr;canvas.height=rect.height*dpr;ctx.setTransform(dpr,0,0,dpr,0,0);particles=Array.from({length:38},()=>({x:Math.random()*rect.width,y:Math.random()*rect.height,r:Math.random()*1.6+.35,v:Math.random()*.23+.05,a:Math.random()*.42+.1,phase:Math.random()*Math.PI*2}));}
function drawParticles(){const rect=canvas.getBoundingClientRect();ctx.clearRect(0,0,rect.width,rect.height);particles.forEach(p=>{p.y-=p.v;p.x+=Math.sin(p.phase+=.009)*.13;if(p.y<-4){p.y=rect.height+4;p.x=Math.random()*rect.width;}ctx.beginPath();ctx.arc(p.x,p.y,p.r,0,Math.PI*2);ctx.fillStyle=`rgba(220,238,202,${p.a})`;ctx.fill();});animFrame=requestAnimationFrame(drawParticles);}
if(ctx){resizeParticles();drawParticles();window.addEventListener('resize',resizeParticles);document.addEventListener('visibilitychange',()=>{if(document.hidden)cancelAnimationFrame(animFrame);else drawParticles();});}
