function getStore(k){try{return JSON.parse(localStorage.getItem(k)||"[]")}catch(e){return []}}
function setStore(k,v){localStorage.setItem(k,JSON.stringify(v))}
function saveCollege(slug,name){const key="simc_saved_colleges";const items=getStore(key);if(!items.find(x=>x.slug===slug)){items.push({slug,name,savedAt:new Date().toISOString()});setStore(key,items)}const el=document.getElementById("saveStatus");if(el)el.textContent=name+" saved to My Student Blueprint prototype.";}
function prefillRori(text){if(typeof toggleChat==='function'){toggleChat()}else{const c=document.getElementById('roriChat'); if(c)c.style.display='block';}const input=document.getElementById('chatText'); if(input){input.value=text; input.focus();}}
