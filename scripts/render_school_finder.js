(() => {
  const panel = document.querySelector('[data-national-school-finder]');
  if (!panel) return;
  const state = panel.querySelector('[name="state"]');
  const query = panel.querySelector('[name="query"]');
  const sector = panel.querySelector('[name="sector"]');
  const status = panel.querySelector('[role="status"]');
  const list = panel.querySelector('ul');
  const more = panel.querySelector('button');
  const cache = new Map();
  let schools = [];
  let limit = 30;
  let pending = false;

  function normalize(text) {
    return text.toLocaleLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
  }

  function showResults() {
    list.replaceChildren();
    more.hidden = true;
    if (!state.value || pending) return;
    const words = normalize(query.value.trim()).split(/\s+/).filter(Boolean);
    const matches = schools.filter(school =>
      (!sector.value || school.type === sector.value || (sector.value === 'Charter' && school.charter))
      && words.every(word => school.search.includes(word))
    );
    for (const school of matches.slice(0, limit)) {
      const item = document.createElement('li');
      const anchor = document.createElement('a');
      anchor.href = school.href;
      anchor.textContent = school.name;
      item.append(anchor, document.createTextNode(' — ' + school.locality + ', ' + school.type));
      if (school.statusLabel) item.append(document.createTextNode(' · ' + school.statusLabel));
      list.appendChild(item);
    }
    status.textContent = matches.length
      ? 'Showing ' + Math.min(limit, matches.length) + ' of ' + matches.length.toLocaleString() + ' matching schools.'
      : 'No matching school. Try a shorter name, another locality or a different school type.';
    more.hidden = matches.length <= limit;
  }

  async function loadState() {
    const selected = state.value;
    schools = [];
    limit = 30;
    pending = true;
    list.replaceChildren();
    more.hidden = true;
    if (!selected) {
      pending = false;
      status.textContent = 'Choose a state to search its school records.';
      return;
    }
    status.textContent = 'Loading school records…';
    try {
      if (!cache.has(selected)) {
        const response = await fetch('/assets/data/k12-directory/' + encodeURIComponent(selected) + '.json');
        if (!response.ok) throw Error('Inventory unavailable');
        const rows = await response.json();
        for (const row of rows) {
          row.search = normalize([row.name, row.locality, row.district, row.county, row.zip, row.grades].join(' '));
        }
        cache.set(selected, rows);
      }
      if (state.value !== selected) return;
      schools = cache.get(selected);
      pending = false;
      showResults();
    } catch {
      if (state.value !== selected) return;
      status.textContent = 'School records could not load. Browse the state directory below or select the state again.';
    }
  }

  state.addEventListener('change', loadState);
  for (const control of [query, sector]) {
    control.addEventListener(control === query ? 'input' : 'change', () => {
      limit = 30;
      showResults();
    });
  }
  more.addEventListener('click', () => { limit += 30; showResults(); });
  if (state.value) loadState();
})();
