// YouTube Campus Pulse provider scaffold for Schools In My City.
// Purpose: return official/latest campus videos for a college hub page.
// Env required: YOUTUBE_API_KEY
// Recommended production flow:
// 1) Prefer a verified official youtubeChannelId per school.
// 2) Fall back to a school-specific search query only when channel ID is missing.
// 3) Cache responses server-side so pages do not hit quota on every visit.
// 4) Keep moderation rules: official channels first, then curated/approved student-life videos.

const YOUTUBE_SEARCH_URL = 'https://www.googleapis.com/youtube/v3/search';

function cleanVideo(item) {
  const id = item?.id?.videoId;
  const snippet = item?.snippet || {};
  if (!id) return null;
  return {
    id,
    title: snippet.title || 'Campus video',
    channelTitle: snippet.channelTitle || '',
    publishedAt: snippet.publishedAt || '',
    thumbnail: snippet.thumbnails?.medium?.url || snippet.thumbnails?.default?.url || '',
    url: `https://www.youtube.com/watch?v=${id}`,
    embedUrl: `https://www.youtube.com/embed/${id}`
  };
}

export default async function handler(req, res) {
  const apiKey = process.env.YOUTUBE_API_KEY;
  const { channelId, q, maxResults = 4 } = req.query || {};

  if (!apiKey) {
    return res.status(200).json({
      status: 'missing_api_key',
      message: 'YouTube API key is not configured yet.',
      videos: []
    });
  }

  const params = new URLSearchParams({
    key: apiKey,
    part: 'snippet',
    type: 'video',
    maxResults: String(Math.min(Number(maxResults) || 4, 8)),
    safeSearch: 'strict',
    order: 'date'
  });

  if (channelId) {
    params.set('channelId', channelId);
  } else if (q) {
    params.set('q', q);
  } else {
    return res.status(400).json({ error: 'Missing channelId or q' });
  }

  try {
    const yt = await fetch(`${YOUTUBE_SEARCH_URL}?${params.toString()}`);
    const data = await yt.json();
    if (!yt.ok) return res.status(yt.status).json({ error: data?.error || 'YouTube request failed', videos: [] });
    const videos = (data.items || []).map(cleanVideo).filter(Boolean);
    res.setHeader('Cache-Control', 's-maxage=21600, stale-while-revalidate=86400');
    return res.status(200).json({ status: 'ok', videos });
  } catch (err) {
    return res.status(500).json({ error: 'YouTube Campus Pulse lookup failed', videos: [] });
  }
}
