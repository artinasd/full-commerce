# Custom Theme & Figma Design Implementation Guide

Use this guide to translate a client's Figma design into a reusable theme without duplicating commerce, checkout, auth, or admin logic.

## Architecture Principle

Separate visual design from business logic:
- **Identity** (`store.json`): name, locale, direction, URL, logo, accent, background, contact, policies.
- **Capabilities** (`store.json` → `features`, `providers`, `commerce`): enabled modules and fulfillments.
- **Design tokens & layouts**: `frontend/src/components/store/storefront.css`, `frontend/stores/themes.json`, and `ThemeHome.tsx`.
- **Merchant-editable content**: CMS home sections, menus, colors, and pages edited inside `/admin` without rebuilding.

## Step-by-Step Workflow

1. **Create the client profile** with `python -m app.cli onboard` (see [new-client-onboarding.md](new-client-onboarding.md)).
2. **Register a theme ID** in `frontend/stores/themes.json` (e.g., `"rose-editorial"`). Use lowercase letters, digits, and hyphens. Set `"theme": "rose-editorial"` in the client's `store.json`.
3. **Map Figma design tokens to CSS layers** in `frontend/src/components/store/storefront.css`:
   ```css
   .merchant[data-store-theme="rose-editorial"] {
     /* Semantic tokens */
     --surface: #fffaf8;
     --surface-strong: #ffffff;
     --ink: #241916;
     --ink-muted: #66514b;
     --brand: #7a3b4e;
     --radius-card: 20px;
     --radius-button: 999px;
   }
   ```
   - Always use CSS **logical properties** (`margin-inline`, `padding-inline`, `border-start-start-radius`, `text-align: start`) so RTL and LTR render accurately.
   - Maintain WCAG AA contrast (≥ 4.5:1 for body text, ≥ 3:1 for large display text).
   - Respect `prefers-reduced-motion: reduce` and include clear `:focus-visible` outlines.
4. **Load fonts locally** (no external CDN leaks in Iran):
   - Place subset `.woff2` files and their license under `frontend/public/fonts/` or import via `fonts.css`.
   - Default interface font is **Vazirmatn**; editorial display option is **Noto Naskh Arabic**.
5. **Compose a custom default homepage** (optional):
   - Add a component in `frontend/src/components/store/ThemeHome.tsx` and register it under your theme ID in `homes`.
   - Reuse the validated `Product[]` feed and `ProductTile` / `ProductMedia` components so stock badges, variant links, pricing, and wishlists continue working.
   - Keep `<h1>` unique per page, use `loading="eager" fetchPriority="high"` for the above-the-fold hero image, and pass accurate `sizes` to `next/image`.
6. **Keep shared commerce routes intact**:
   - Do **not** fork cart, checkout, Zarinpal callback, order receipt, digital library, course classroom, or `/admin`.
   - Customize headers/footers through `StoreChrome.tsx` while keeping account links, search, cart badge, mobile drawer, and skip-to-content link accessible.
7. **Add custom CMS section types** (only if the client needs reusable sections not in `sectionLabels`):
   - Add typed Pydantic schema in `backend/app/services/storefront.py`.
   - Add editor controls in `frontend/src/components/admin/StorefrontManager.tsx`.
   - Add safe React renderer in `frontend/src/components/store/StorefrontContent.tsx` (never use `dangerouslySetInnerHTML`).
   - Preserve backward compatibility for older saved revisions.
8. **Verify across breakpoints and modes**:
   - Run `.\scripts\dev-store.ps1 <preset> <profile>` (or `preview.ps1`).
   - Test **375px** (mobile), **768px** (tablet), and **1440px** (desktop), both light and dark modes, with keyboard navigation.
   - Run `npm run lint`, `npm run typecheck`, and `npm run build` with `STORE_PROFILE=<profile>`.

## Assets & Licensing

- Store custom logos/heroes under `frontend/public/stores/`.
- Optimize hero images to WebP (typically 1200–1600 px wide, < 250 KiB).
- Record font and photography licenses with the client handover package. Replace all demo imagery before launch.
