
(function(){
  const folderKey = 'simc_service_folder_v1';
  const categories = [
    'Tutoring & Academic Support','IEP / 504 & School Meeting Support','Therapy, Speech, OT & Wellness','After-School & Enrichment','Test Prep, College & Career Planning','Transportation, Summer & Wraparound Help'
  ];
  function esc(v){return String(v==null?'':v).replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));}
  function providers(){return Array.isArray(window.SIMC_SERVICE_PROVIDERS)?window.SIMC_SERVICE_PROVIDERS:[];}
  function loadFolder(){try{return JSON.parse(localStorage.getItem(folderKey)||'[]')}catch(e){return []}}
  function saveFolder(items){localStorage.setItem(folderKey, JSON.stringify(items)); renderFolder(); updateSavedCounts();}
  function byId(id){return providers().find(p=>p.id===id) || loadFolder().find(p=>p.id===id);}
  window.saveServiceProvider = function(id){
    const p = byId(id); if(!p) return;
    const items = loadFolder();
    if(!items.some(x=>x.id===id)) items.push({...p, status:'Saved', note:''});
    saveFolder(items);
    const msg=document.querySelector('[data-service-save-status]');
    if(msg) msg.textContent = (p.name||'Provider') + ' saved to your Service Folder.';
  };
  window.removeServiceProvider = function(id){saveFolder(loadFolder().filter(p=>p.id!==id));};
  window.updateServiceProviderStatus = function(id,val){const items=loadFolder(); const item=items.find(p=>p.id===id); if(item){item.status=val; saveFolder(items);}};
  window.updateServiceProviderNote = function(id,val){const items=loadFolder(); const item=items.find(p=>p.id===id); if(item){item.note=val; localStorage.setItem(folderKey, JSON.stringify(items));}};
  window.askRoriAboutProvider = function(id){
    const p = byId(id); if(!p) return;
    const prompt = 'Help me compare this school support option: '+p.name+' in '+p.city+', '+p.state+'. Category: '+p.category+'. What should I verify before contacting them?';
    if(typeof window.prefillRori==='function') window.prefillRori(prompt); else { const input=document.getElementById('chatText'); if(input){input.value=prompt; input.focus();}}
  };
  function categoryOptions(selected){return '<option value="all">All service types</option>'+categories.map(c=>`<option value="${esc(c)}" ${selected===c?'selected':''}>${esc(c)}</option>`).join('');}
  function providerCard(p, saved){
    const rating = p.rating ? `<span class="google-rating">★ ${esc(p.rating)} ${p.reviewCount?`<small>(${esc(p.reviewCount)} reviews)</small>`:''}</span>` : '<span class="google-rating muted">Rating appears after Google import</span>';
    const verify = p.verified ? '<span class="verified-pill">Verified</span>' : '<span class="verified-pill pending">Import-ready</span>';
    const phone = p.phone ? `<a class="mini-action" href="tel:${esc(p.phone)}">Call</a>` : '<span class="mini-action disabled">Call after import</span>';
    const site = p.website ? `<a class="mini-action" href="${esc(p.website)}" target="_blank" rel="noopener">Website</a>` : '<span class="mini-action disabled">Website after import</span>';
    const place = p.googlePlaceUrl ? `<a class="mini-action" href="${esc(p.googlePlaceUrl)}" target="_blank" rel="noopener">Google profile</a>` : '<span class="mini-action disabled">Google profile after import</span>';
    return `<article class="google-provider-card" data-provider-id="${esc(p.id)}">
      <div class="provider-map-tile"><span>G</span><small>${esc(p.city)}</small></div>
      <div class="provider-card-body">
        <div class="provider-card-top"><div><span class="provider-category">${esc(p.category)}</span><h3>${esc(p.name)}</h3></div>${verify}</div>
        <p class="provider-address">${esc(p.address || (p.city+', '+p.state))}</p>
        <div class="provider-card-meta">${rating}<span>${esc(p.source||'Provider source pending')}</span></div>
        <p>${esc(p.summary||'Provider details can be added after import or claim.')}</p>
        <p class="provider-fit-note">${esc(p.fitNote||'Verify fit, availability, credentials, and communication style before choosing a provider.')}</p>
        <div class="provider-actions">${phone}${site}${place}<button onclick="saveServiceProvider('${esc(p.id)}')" class="mini-action save">${saved?'Saved':'Save to Service Folder'}</button><button onclick="askRoriAboutProvider('${esc(p.id)}')" class="mini-action rori">Ask Rori</button></div>
      </div>
    </article>`;
  }
  function bindMarketplace(shell){
    const state=shell.dataset.marketState||''; const city=shell.dataset.marketCity||''; const marketCategory=shell.dataset.marketCategory||'';
    const cat=shell.querySelector('[data-provider-category]');
    const q=shell.querySelector('[data-provider-search]');
    const results=shell.querySelector('[data-provider-results]');
    const count=shell.querySelector('[data-provider-count]');
    if(cat && !cat.innerHTML.trim()) cat.innerHTML=categoryOptions(marketCategory ? categories.find(c => providers().some(p=>p.categorySlug===marketCategory && p.category===c)) || 'all' : 'all');
    function render(){
      const query=(q?.value||'').toLowerCase().trim(); const c=(cat?.value||'all');
      const savedIds=new Set(loadFolder().map(x=>x.id));
      let rows=providers().filter(p=>(!state||p.state===state||p.stateName===state) && (!city||p.city===city) && (!marketCategory||p.categorySlug===marketCategory));
      if(c && c!=='all') rows=rows.filter(p=>p.category===c);
      if(query) rows=rows.filter(p=>[p.name,p.category,p.city,p.state,p.address,p.summary,p.fitNote].join(' ').toLowerCase().includes(query));
      if(count) count.textContent=rows.length+' provider card'+(rows.length===1?'':'s')+' ready';
      if(results) results.innerHTML= rows.length ? rows.map(p=>providerCard(p,savedIds.has(p.id))).join('') : '<div class="provider-empty"><strong>No cards match yet.</strong><p>Try another category or city. Once Google Business Profile records are imported, live provider cards will appear in this same space.</p></div>';
    }
    q?.addEventListener('input',render); cat?.addEventListener('change',render); render();
  }
  function updateSavedCounts(){document.querySelectorAll('[data-service-folder-count]').forEach(el=>{const n=loadFolder().length; el.textContent=n+' saved';});}
  function renderFolder(){
    const box=document.querySelector('[data-service-folder]'); if(!box) return;
    const items=loadFolder();
    const count=document.querySelector('[data-folder-total]'); if(count) count.textContent=items.length+' saved service card'+(items.length===1?'':'s');
    if(!items.length){box.innerHTML='<div class="provider-empty"><strong>Your Service Folder is empty.</strong><p>Use city or state service pages to save tutoring, IEP/504, therapy, after-school, college planning, and wraparound support cards here.</p></div>'; return;}
    const groups = categories.map(c=>[c,items.filter(p=>p.category===c)]).filter(([c,rows])=>rows.length);
    box.innerHTML = groups.map(([cat,rows])=>`<section class="folder-group"><h2>${esc(cat)}</h2><div class="folder-grid">${rows.map(p=>`<article class="saved-service-card"><div><span class="provider-category">${esc(p.city)}, ${esc(p.state)}</span><h3>${esc(p.name)}</h3><p>${esc(p.summary||'Saved service card.')}</p></div><label>Status <select onchange="updateServiceProviderStatus('${esc(p.id)}',this.value)"><option ${p.status==='Saved'?'selected':''}>Saved</option><option ${p.status==='Contacted'?'selected':''}>Contacted</option><option ${p.status==='Comparing'?'selected':''}>Comparing</option><option ${p.status==='Not a fit'?'selected':''}>Not a fit</option></select></label><label>Family notes <textarea oninput="updateServiceProviderNote('${esc(p.id)}',this.value)" placeholder="Add questions, call notes, schedule concerns...">${esc(p.note||'')}</textarea></label><div class="provider-actions"><button class="mini-action rori" onclick="askRoriAboutProvider('${esc(p.id)}')">Ask Rori</button><button class="mini-action" onclick="removeServiceProvider('${esc(p.id)}')">Remove</button></div></article>`).join('')}</div></section>`).join('');
  }
  document.addEventListener('DOMContentLoaded',()=>{document.querySelectorAll('[data-service-marketplace]').forEach(bindMarketplace); renderFolder(); updateSavedCounts();});
})();
