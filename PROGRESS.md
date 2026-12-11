# Nationwide release checkpoint · 2026-12-11

Work on editorial/nationwide-schools, PR #1. Production main 7356e40. Preserve the Loop tracker.
Run 48877651156 at 970ae4b passed directory checks and uploaded editorial inventory before cancellation during final packaging with 25,573 sitemap destinations. Mobile preview 48877651113 passed. Six approved School Commons activities use Hope Holcer and Eric Gibbons embeds. Keep unapproved media out of the site.

|Inventory|Total|Individually sourced|Remaining|
|---|---:|---:|---:|
|States|50|50|0|
|Localities|35,236|544|34,692|
|K–12|123,396|338|123,058|
|Colleges|3,947|362|3,585|

All 453 distinct IDs in the recovered JSON batches, including the final 36, already exist. Do not count generated directory facts as researched notes.
Production homepage and States loaded. Production and PR preview /school-commons/ returned Page not found before dcbda76. Netlify now configured to stage and verify the generated site. Netlify built dcbda76 and began uploading 321,489 preview files. Production was still 7356e40. Check current deployment before claiming release.

## Changes through 2c69391
- Added Geneseo, IL city and three NY/IL school notes. Remaining individually researched entries total 161,335.
- K–12 grade navigation and School microdata tested on 100,937 public records and 91,723 matching fragment links. Full directory verification passed at 970ae4b.
- College visitor questions use directory fields and exclude individual guides. Rebuilt 3,998 college pages in isolated test including one closure record. Duplicate titles, descriptions, repeated opening groups, landmark, heading and missing schema flags cleared on that fixture. Missing global links and sitemap in isolated test require integrated crawl.
- Audit checks include viewport and zoom. Full crawl, deployed performance, and manual accessibility checks outstanding.

## Next sourced batch, through 04ceec3
Branch editorial/next-sourced-guides descends from ee64638. Six additional New York localities, seven Staten Island schools and twelve colleges are keyed to the Census, NCES and IPEDS inventories. All 25 passed the batch checker. The local build rendered all 374 college notes and the seven new K–12 notes. The 345 school and 374 college records have unique headings and bodies within each registry. Expected after integration: 550 locality, 345 school, 374 college and 50 state notes, pending reconciliation. Remaining expected 34,686 localities, 123,051 schools and 3,573 colleges.
Homepage copy and navigation revised. Six classroom prompts and linked LearningResource data added. Seven Commons pages tested both public and private; drafts excluded from structured data.

## Integrated checkpoint · 2026-12-11
PR #2 merged into PR #1 at 0de568a. All 25 new answers included. Mobile controls passed at 320, 375, 390, 430, 768 and 1280 CSS pixels on the batch branch. Current release gate is the latest PR #1 build, not an earlier preview.

- Baseline [48878622097](https://github.com/elitemediagroup1/schoolsinmycity1/actions/runs/48878622097) inspected 321,448 pages, 25,573 indexable and 25,573 sitemap destinations, no error-level findings. There were 94 title warnings and 624 review flags. These included 317 similar openings, 227 source checks, 39 short introductions, 30 landmark and 11 structured data checks. Recheck after state title, introduction, landmark, guide and Commons changes. Do not equate directory comparisons with researched entries.
- Netlify preview dcbda76 passed: 50 state links, six Commons activities with embeds at 390px, Tottenville primary record link, Geneseo and Stanford search results. This is an earlier build. Subsequent rebuilds found a cached dist directory. Stage the site on the same filesystem and swap only after verification.
- Production last observed 7356e40. No nationwide production release verified as of this checkpoint.

## Restart
1. Read the head of editorial/nationwide-schools and check the matching Netlify preview, mobile and directory workflows. Inspect the last crawl summary and its examples. Use the latest successful nationwide-editorial-coverage artifact or [16571081707](https://github.com/elitemediagroup1/schoolsinmycity1/actions/runs/48878622097/artifacts/16571081707) as fallback, excluding already committed IDs. Rebuild with bash scripts/build_netlify.sh.
2. Continue remaining-cities.jsonl, remaining-k12-schools.jsonl and remaining-colleges.jsonl at the first unmatched entry in each. Skip status holds. Verify primary sources and reconcile by stable IDs. Projected remaining 161,310 overall pending the combined run.
3. Check /states/, /school-commons/, /colleges/new-york/, /k12 and /college in preview, plus robots, canonicals and representative sitemap destinations. Verify mobile, actual load performance and accessibility. Recheck all after publication and update this checkpoint.
