
(function () {
  function esc(value) {
    return String(value || '').replace(/[&<>'"]/g, function (c) {
      return ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]);
    });
  }

  function buildFallback(el) {
    const school = el.dataset.schoolName || 'this school';
    const query = el.dataset.youtubeQuery || (school + ' official YouTube campus tour student life');
    const encoded = encodeURIComponent(query);
    return '' +
      '<div class="youtube-pulse-grid fallback">' +
        '<article class="youtube-card youtube-fallback-card">' +
          '<div class="youtube-thumb youtube-logo-thumb">▶</div>' +
          '<div class="youtube-card-body">' +
            '<h3>Campus videos are ready to connect</h3>' +
            '<p>Once the official YouTube source is verified, this space will show recent campus tours, admissions clips, student-life videos, and department features for ' + esc(school) + '.</p>' +
            '<a class="btn alt" target="_blank" rel="noopener" href="https://www.youtube.com/results?search_query=' + encoded + '">Search YouTube for this school</a>' +
          '</div>' +
        '</article>' +
      '</div>';
  }

  function renderVideos(el, videos) {
    if (!videos || !videos.length) {
      el.querySelector('[data-youtube-results]').innerHTML = buildFallback(el);
      return;
    }
    const html = '<div class="youtube-pulse-grid">' + videos.map(function (v, i) {
      const thumb = v.thumbnail ? '<img src="' + esc(v.thumbnail) + '" alt="" loading="lazy" decoding="async" />' : '<div class="youtube-thumb youtube-logo-thumb">▶</div>';
      return '<article class="youtube-card">' +
        '<a class="youtube-thumb" href="' + esc(v.url) + '" target="_blank" rel="noopener" aria-label="Watch ' + esc(v.title) + '">' + thumb + '<span>Watch</span></a>' +
        '<div class="youtube-card-body">' +
          '<h3>' + esc(v.title) + '</h3>' +
          '<p>' + esc(v.channelTitle) + '</p>' +
          (i === 0 ? '<button class="btn alt" type="button" data-embed-video="' + esc(v.id) + '">Preview on page</button>' : '<a class="text-link" href="' + esc(v.url) + '" target="_blank" rel="noopener">Open on YouTube</a>') +
        '</div>' +
      '</article>';
    }).join('') + '</div>';
    el.querySelector('[data-youtube-results]').innerHTML = html;
  }

  async function loadPulse(el) {
    const results = el.querySelector('[data-youtube-results]');
    if (!results) return;
    const channelId = el.dataset.youtubeChannelId || '';
    const query = el.dataset.youtubeQuery || '';
    const params = new URLSearchParams();
    if (channelId) params.set('channelId', channelId);
    if (query) params.set('q', query);
    params.set('maxResults', '4');

    results.innerHTML = '<div class="pulse-loading">Looking for recent campus videos…</div>';

    try {
      const response = await fetch('/api/youtube-campus-pulse?' + params.toString(), { headers: { 'Accept': 'application/json' } });
      const data = await response.json();
      if (!response.ok || !data || data.status === 'missing_api_key') throw new Error('fallback');
      renderVideos(el, data.videos || []);
    } catch (err) {
      results.innerHTML = buildFallback(el);
    }
  }

  document.addEventListener('click', function (event) {
    const btn = event.target.closest('[data-embed-video]');
    if (!btn) return;
    const card = btn.closest('.youtube-campus-pulse');
    const frameWrap = card && card.querySelector('[data-youtube-embed]');
    const id = btn.dataset.embedVideo;
    if (!frameWrap || !id) return;
    frameWrap.innerHTML = '<iframe loading="lazy" src="https://www.youtube.com/embed/' + encodeURIComponent(id) + '" title="Campus video preview" allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share" allowfullscreen></iframe>';
    frameWrap.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  });

  document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('.youtube-campus-pulse').forEach(loadPulse);
  });
})();
