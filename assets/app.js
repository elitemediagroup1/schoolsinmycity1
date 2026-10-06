// EMG Loop first-party website intelligence. app.js is shared across the site.
(function(){
  if (document.querySelector('script[data-property="schoolsinmycity"]')) return;
  const loop = document.createElement('script');
  loop.src = 'https://app.emgloop.com/sdk/emg-loop.js';
  loop.dataset.property = 'schoolsinmycity';
  loop.dataset.ingestKey = 'pk_emg_schoolsinmycity';
  loop.dataset.organization = 'servicesinmycity-demo';
  loop.async = true;
  document.head.appendChild(loop);
})();

const $ = (s, r=document) => r.querySelector(s);
const $$ = (s, r=document) => [...r.querySelectorAll(s)];
const storeKey = 'simc_student_profiles';
function loadProfiles(){ try { return JSON.parse(localStorage.getItem(storeKey)||'[]') } catch(e){ return [] } }
function saveProfiles(p){ localStorage.setItem(storeKey, JSON.stringify(p)); renderProfiles(); }
function renderProfiles(){ const box=$('#profiles'); if(!box) return; const profiles=loadProfiles(); box.innerHTML = profiles.length ? profiles.map((p,i)=>`<div class="profile"><strong>${p.name||'Student '+(i+1)}</strong><br><span>${p.stage||'Stage not set'} • ${p.location||'Location not set'}</span><p>${p.focus||'No focus added yet.'}</p><button class="btn alt" onclick="deleteProfile(${i})">Remove</button></div>`).join('') : '<p>No student profiles yet. Add one to start your Blueprint.</p>'; }
function deleteProfile(i){ const p=loadProfiles(); p.splice(i,1); saveProfiles(p); }
$('#studentForm')?.addEventListener('submit', e => { e.preventDefault(); const f=e.target; const p=loadProfiles(); p.push({name:f.name.value, stage:f.stage.value, location:f.location.value, focus:f.focus.value, services:[...f.querySelectorAll('input[name="services"]:checked')].map(x=>x.value)}); saveProfiles(p); f.reset(); $('#blueprintOutput').innerHTML = `<div class="cta-band"><h2>Your My Student Blueprint starter plan is ready.</h2><p>Rori would prioritize ${p[p.length-1].focus || 'your student goals'}, then help compare schools, services, questions, and next steps for this profile.</p><a href="guides.html" class="btn">Explore Guides</a></div>`; });
renderProfiles();

function toggleChat(){ const c=$('#roriChat'); if(c) c.style.display = c.style.display==='none'?'block':'none'; }
async function sendChat(){ const input=$('#chatText'); const body=$('#chatBody'); if(!input||!body||!input.value.trim()) return; const txt=input.value.trim(); body.innerHTML += `<div class="msg user">${txt}</div>`; input.value=''; body.scrollTop=body.scrollHeight; let reply='I can help with that. For launch, I can build a My Student Blueprint, suggest questions to ask, or help compare schools and services. When the Anthropic endpoint is connected, this chat will use the live Rori agent.'; try { const res= await fetch('/api/rori-chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message:txt})}); if(res.ok){ const data=await res.json(); reply=data.reply||reply; }} catch(e){}
body.innerHTML += `<div class="msg bot">${reply}</div>`; body.scrollTop=body.scrollHeight; }

// K–12 Product Direction V2 interactions: fast filter, expandable profile previews, Rori/Lexi-safe prompts.
function normalizeText(v){return (v||'').toString().toLowerCase().trim();}
function schoolCardMatches(card, query, filters){
  const hay=normalizeText(card.innerText+' '+Object.values(card.dataset).join(' '));
  const q=normalizeText(query);
  if(q && !hay.includes(q)) return false;
  for(const [key,val] of Object.entries(filters||{})){
    if(!val || val==='all') continue;
    const data=normalizeText(card.dataset[key]);
    if(!data.includes(normalizeText(val))) return false;
  }
  return true;
}
function updateSchoolDirectory(scope=document){
  const shell=scope.querySelector('[data-school-directory]'); if(!shell) return;
  const query=shell.querySelector('[data-school-search]')?.value||'';
  const filters={
    type:shell.querySelector('[data-filter="type"]')?.value||'all',
    grades:shell.querySelector('[data-filter="grades"]')?.value||'all',
    district:shell.querySelector('[data-filter="district"]')?.value||'all',
    county:shell.querySelector('[data-filter="county"]')?.value||'all'
  };
  let shown=0;
  shell.querySelectorAll('.school-card-v2').forEach(card=>{
    const match=schoolCardMatches(card, query, filters);
    card.style.display=match?'block':'none'; if(match) shown++;
  });
  const results=shell.querySelector('.school-results');
  if(results) results.classList.toggle('empty', shown===0);
  const count=shell.querySelector('[data-result-count]'); if(count) count.textContent=shown+' profile'+(shown===1?'':'s')+' shown';
}
function bindSchoolDirectory(){
  document.querySelectorAll('[data-school-directory]').forEach(shell=>{
    shell.querySelectorAll('input,select').forEach(el=>el.addEventListener('input',()=>updateSchoolDirectory(shell)));
    shell.querySelectorAll('[data-chip]').forEach(chip=>chip.addEventListener('click',()=>{
      const target=shell.querySelector('[data-filter="'+chip.dataset.chipFilter+'"]'); if(target){target.value=chip.dataset.chip; updateSchoolDirectory(shell);} 
      shell.querySelectorAll('[data-chip-filter="'+chip.dataset.chipFilter+'"]').forEach(c=>c.classList.remove('active')); chip.classList.add('active');
    }));
    updateSchoolDirectory(shell);
  });
}
function toggleSchoolProfile(btn){ const card=btn.closest('.school-card-v2'); if(card){ card.classList.toggle('open'); btn.textContent=card.classList.contains('open')?'Collapse profile':'View profile summary'; }}
function askLexiSchool(name){ toggleChat(); const input=document.querySelector('#chatText'); if(input){ input.value='What should I know before choosing '+name+'? Use only public information and tell me what still needs verification.'; input.focus(); }}
function saveSchoolProfile(name){ const key='simc_saved_schools'; let saved=[]; try{saved=JSON.parse(localStorage.getItem(key)||'[]')}catch(e){} if(!saved.includes(name)) saved.push(name); localStorage.setItem(key,JSON.stringify(saved)); const status=document.querySelector('#saveStatus'); if(status) status.textContent=name+' saved to this browser prototype.'; }
document.addEventListener('DOMContentLoaded', bindSchoolDirectory);

// Service provider images: prefer real business media; fall back safely to branded category art.
function pickProviderImage(img){
  if(!img) return;
  const fallback = img.dataset.fallbackSrc || img.getAttribute('src') || '';
  const business = (img.dataset.businessImage || '').trim();
  const logo = (img.dataset.logoImage || '').trim();
  const chosen = business || logo || fallback;
  if(chosen && img.getAttribute('src') !== chosen){ img.setAttribute('src', chosen); }
  img.onerror = function(){
    const current = img.getAttribute('src') || '';
    if(fallback && current !== fallback){
      img.setAttribute('src', fallback);
    } else {
      const media = img.closest('.provider-media');
      if(media) media.classList.add('provider-media-fallback');
    }
  };
}
function bindProviderImages(scope=document){
  scope.querySelectorAll('img.provider-photo').forEach(pickProviderImage);
}
function setProviderBusinessImage(card, imageUrl, logoUrl){
  // Future Google Places / claimed-provider ingestion hook.
  const root = typeof card === 'string' ? document.querySelector(card) : card;
  if(!root) return;
  const img = root.querySelector('img.provider-photo');
  if(!img) return;
  if(imageUrl) img.dataset.businessImage = imageUrl;
  if(logoUrl) img.dataset.logoImage = logoUrl;
  pickProviderImage(img);
}
document.addEventListener('DOMContentLoaded', ()=>bindProviderImages(document));

function filterCollegeCards(){
  const q=(document.getElementById('collegeSearch')?.value||'').toLowerCase().trim();
  const t=(document.getElementById('collegeTagFilter')?.value||'').toLowerCase().trim();
  let shown=0;
  document.querySelectorAll('.all-college-card').forEach(c=>{
    const hay=((c.dataset.search||'')+' '+(c.dataset.name||'')+' '+(c.dataset.state||'')+' '+(c.dataset.tags||'')+' '+c.textContent).toLowerCase();
    const ok=(!q||hay.includes(q))&&(!t||hay.includes(t));
    c.style.display=ok?'flex':'none'; if(ok) shown++;
  });
  const count=document.getElementById('collegeResultCount');
  if(count) count.textContent=shown+' hub'+(shown===1?'':'s')+' shown';
}

function prefillRori(text){if(typeof toggleChat==='function'){const c=document.getElementById('roriChat');if(c&&c.style.display==='none')toggleChat();}else{const c=document.getElementById('roriChat');if(c)c.style.display='block';}const input=document.getElementById('chatText');if(input){input.value=text;input.focus();}}
