# Schools In My City — Designer Layout Pass

## Layout fixes applied
- Tightened the sticky header and navigation so the logo no longer dominates the top bar.
- Added a cropped logo asset for cleaner header/footer usage.
- Rebalanced hero sections with stronger spacing, consistent image framing, cleaner CTA treatment, and better dark-background contrast.
- Standardized card spacing, card shadows, image heights, hover states, and text hierarchy.
- Converted guide library cards into a more polished responsive grid.
- Improved article page readability, table-of-contents treatment, CTA bands, FAQ details, and text measure.
- Added mobile menu support to guide/article pages where it was missing.
- Improved mobile responsiveness across hero sections, guide grids, form cards, and chat placement.
- Verified local asset links and internal page links resolve.

## Files changed
- `assets/styles.css`
- `assets/schools-logo-cropped.png` added
- Header/footer logo references updated across HTML pages
- Guide article headers updated to include mobile menu button

## Hero image scale adjustment
- Expanded the hero-only content wrapper so the desktop hero uses more available screen width.
- Rebalanced the desktop hero grid from copy-heavy to image-forward.
- Increased the Rori hero panel minimum height and shifted the art to a wider 16:9 presentation.
- Preserved responsive behavior so tablet/mobile still stack cleanly without overflow.
