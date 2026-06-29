(function(){
  const fallbackCampus = 'assets/college-campus-lifestyle.webp';
  function relFallback(img){
    const level = (img.getAttribute('data-depth') || '').trim();
    return (level ? level + '/' : '') + fallbackCampus;
  }
  function faviconUrl(domain){
    if(!domain) return '';
    return 'https://www.google.com/s2/favicons?sz=128&domain_url=' + encodeURIComponent(domain);
  }
  async function wikiImage(title){
    if(!title) return null;
    const clean = title.replace(/\s+/g,'_');
    const tries = [clean, clean.replace(/–/g,'-')];
    for(const t of tries){
      try{
        const res = await fetch('https://en.wikipedia.org/api/rest_v1/page/summary/' + encodeURIComponent(t), {mode:'cors'});
        if(!res.ok) continue;
        const data = await res.json();
        if(data && data.thumbnail && data.thumbnail.source) return data.thumbnail.source.replace(/\/\d+px-/, '/960px-');
        if(data && data.originalimage && data.originalimage.source) return data.originalimage.source;
      }catch(e){}
    }
    return null;
  }
  function hydrateLogos(){
    document.querySelectorAll('[data-logo-domain]').forEach(el=>{
      const domain = el.getAttribute('data-logo-domain');
      if(!domain || el.dataset.logoLoaded) return;
      el.dataset.logoLoaded='1';
      const img = new Image();
      img.alt = (el.getAttribute('data-school-name') || 'School') + ' logo';
      img.loading='lazy'; img.decoding='async';
      img.onload = function(){
        if(img.naturalWidth < 16 || img.naturalHeight < 16) return;
        el.classList.add('has-img');
        el.innerHTML='';
        el.appendChild(img);
      };
      img.onerror = function(){ el.classList.remove('has-img'); };
      img.src = faviconUrl(domain);
    });
  }
  async function hydrateCampusImages(){
    const imgs = Array.from(document.querySelectorAll('img[data-wiki-title]'));
    await Promise.all(imgs.map(async img=>{
      if(img.dataset.wikiLoaded) return;
      img.dataset.wikiLoaded='1';
      const title = img.getAttribute('data-wiki-title');
      const src = await wikiImage(title);
      if(src){ img.src = src; img.classList.add('wiki-loaded'); }
      img.onerror = function(){ img.src = relFallback(img); img.classList.add('fallback-loaded'); };
    }));
  }
  document.addEventListener('DOMContentLoaded',()=>{hydrateLogos(); hydrateCampusImages();});
})();
