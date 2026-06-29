# Schools In My City — Three-State College Expansion README

## What this build contains

This build expands the College section into state-to-school architecture for the first three states:

- New York: 92 school hub pages
- New Jersey: 45 school hub pages
- Florida: 56 school hub pages

Total generated college hub pages: 193.

## Important production note

The inventory file is `content/college_inventory_three_state.json`. Treat it as the implementation inventory and verify it against the final College Scorecard/IPEDS import before indexing at scale. The page system is built for degree-granting college discovery, not a full mixed list of every certificate-only training provider.

## Content standard used

We backed away from the 3,000–4,000 word standard for every college because it does not scale cleanly and risks padded content. The new college standard is:

- Standard college hub: roughly 1,200–1,800 words of unique advisor-style content.
- High-priority flagship pages can be expanded later to 2,000–2,500 words.
- Smaller/community/specialized schools can sit closer to 900–1,200 words if the page remains useful and specific.

Every school page includes:

1. School identity block
2. Advisor's Read
3. What it feels like here
4. Academic Fit
5. Professor Pulse placeholder
6. Campus Pulse placeholder
7. Cost/value/practical reality
8. Who should look closer / compare alternatives
9. Ask Rori prompts

## What Matt plugs in next

For each college object, plug in:

- official URL
- admissions URL
- financial aid URL
- logo asset or approved logo URL
- campus hero image
- gallery images
- official social handles or feed IDs
- professor score fields and source link
- cost/admissions/outcomes fields from College Scorecard or approved source
- program list / top majors

## Do not touch guide copy

Per Charlie's instruction, the 50 guide articles were not edited in this build. A hash check is included in `COLLEGE_THREE_STATE_EXPANSION_QA.json`.
