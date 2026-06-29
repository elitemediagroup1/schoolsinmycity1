# College visibility and media fix QA

- Source rollback/build used: `schools_in_my_city_college_directory_visibility_fix.zip`
- Total college hub pages in inventory: 193
- New York: 92
- New Jersey: 45
- Florida: 56

## What was fixed

1. `college.html` no longer shows only three featured examples. It now exposes the full three-state directory with all 193 school cards.
2. State college pages now use visual school cards instead of plain text-only cards.
3. College hub pages and cards are wired for real media:
   - logos attempt to load from the school website domain/favicon signal when available
   - campus images attempt to load from Wikipedia/Wikimedia by school name
   - SIMC local images remain as safe fallbacks
4. Added `assets/college-media-loader.js` and `content/college_media_sources.json`.

## Production note for Matt

This is a safe front-end media bridge, not the final licensed-asset pipeline. For production, replace/augment `logoDomain`, `logoAsset`, `campusHeroAsset`, and `galleryImages` with approved school assets or API-sourced images cached locally.

## Guide protection

No guide article files were edited by this patch.


## CACHE IMAGE NOTE FOR MATT
Do not rely on hotlinked external school images or favicon/logo calls in production. Use the current `logoDomain`, `wikiTitle`, `campusHeroAsset`, and `galleryImages` fields as source hints only. The production process should fetch/verify approved school logos and campus photos, cache the image files locally or in R2/CDN, and then write the cached paths back into the college inventory (`logoAsset`, `campusHeroAsset`, `galleryImages`). If a school does not have an approved image yet, keep the SIMC branded fallback image so no broken media appears on the public page.
