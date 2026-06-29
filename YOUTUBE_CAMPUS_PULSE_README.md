# YouTube Campus Pulse Wiring

This build adds a reusable YouTube Campus Pulse layer to the college hub pages.

## What changed

- Added `assets/youtube-campus-pulse.js`.
- Added CSS for `.youtube-campus-pulse` cards in `assets/styles.css`.
- Added `api/youtube-campus-pulse.js` serverless scaffold.
- Added `content/college_youtube_sources.json` with one record per college.
- Added `youtubeSearchQuery` and `youtubeChannelId` fields to `content/college_inventory_three_state.json`.
- Patched 193 individual college hub pages so each Campus Pulse section can load recent YouTube videos.

## How it works

Each college page contains:

```html
<div class="youtube-campus-pulse"
  data-school-name="School Name"
  data-youtube-channel-id=""
  data-youtube-query="School Name City State official YouTube campus tour admissions student life">
```

The front-end script calls:

```txt
/api/youtube-campus-pulse?channelId=...&q=...&maxResults=4
```

The API prefers `channelId` when present. If no channel ID exists, it uses the school-specific query.

## Production setup

1. Add `YOUTUBE_API_KEY` to the deployment environment.
2. Verify official YouTube channel IDs for priority schools.
3. Populate `youtubeChannelId` in `content/college_youtube_sources.json` and/or the college inventory.
4. Prefer official channels first. Use query fallback only as a temporary discovery method.
5. Cache API responses server-side. The scaffold sets a CDN cache header.
6. Do not show unmoderated student-tagged video feeds until moderation rules exist.

## Fallback behavior

If the API is not configured yet, the page does not break. It shows a clean fallback card linking to a YouTube search for that school's campus videos.

## Notes

- Guide article copy was not changed in this build.
- This is a wiring layer, not a verified source database. Channel IDs still need source verification before production launch.
