# Schools In My City — Built Draft

Static site package using the current available Rori and Schools In My City assets.

## Included
- Homepage
- K–12 hub
- College hub
- Services hub
- Rori page
- My Student Blueprint with localStorage multi-student profiles
- Guides hub
- 50 long-form guide article pages
- Rori chat front-end with `/api/rori-chat.js` scaffold

## Deploy
Upload the `schools_in_my_city_site` folder to Netlify or your static host.

## Notes
The Rori chat UI has a fallback response until the Anthropic endpoint/API key is connected server-side.


## Final Build Notes

This build uses `schools_in_my_city_hero_rori_scaled (1).zip` as the source of truth. Additional generated images were added with clean filenames under `/assets/` and `/assets/generated/`.

Primary pages: `index.html`, `k12.html`, `college.html`, `services.html`, `blueprint.html`, `rori.html`, `guides.html`.
