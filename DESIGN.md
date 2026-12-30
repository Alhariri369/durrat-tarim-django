---
name: durrat-tarim
version: "8.0.1"
dials:
  energy: 1
  rhythm: 2
  motion: 2
colors:
  primary: "#6b4c8c"
  secondary: "#1f1629"
  accent: "#a974c4"
  background: "#f7f3fa"
  surface: "#ffffff"
  gold: "#b88928"
  gold_soft: "#f6efe0"
  text: "var(--color-secondary)"       # live input.css alias (unused in UI)
  text_muted: "var(--color-secondary)" # live input.css alias (WARNING: full ink #1f1629, not muted)
  border: "color-mix(in srgb, var(--color-secondary) 12%, transparent)"
  border_strong: "var(--color-secondary)"
  focus: "var(--color-primary)"
  focus_ring: "var(--color-primary)"
  overlay: "color-mix(in srgb, var(--color-background) 80%, black)"
  success: "#059669"
  warning: "#d97706"
  error: "#dc2626"
  info: "#2563eb"
  whatsapp: "#1fa855"
  instagram: "#e1306c"
  instagram_start: "#f58529"
  instagram_mid: "#dd2a7b"
  instagram_end: "#8134af"
  tiktok: "#111111"
  rose_50: "#fff1f2"
  rose_100: "#ffe4e6"
  rose_200: "#fecdd3"
  rose_300: "#fda4af"
  rose_400: "#fb7185"
  rose_500: "#f43f5e"
  rose_600: "#e11d48"
  rose_700: "#be123c"
  rose_800: "#9f1239"
  rose_900: "#881337"
  rose_950: "#4c0519"
surface_vars:
  surface_border: "color-mix(in srgb, var(--color-secondary) 10%, transparent)"
  surface_border_hover: "color-mix(in srgb, var(--color-primary) 28%, transparent)"
  surface_shadow: "0 1px 3px color-mix(in srgb, var(--color-secondary) 5%, transparent)"
  surface_shadow_hover: "0 10px 28px color-mix(in srgb, var(--color-secondary) 8%, transparent)"
fonts:
  display: '"El Messiri", "Tajawal", Georgia, serif'
  el_messiri: '"El Messiri", "Tajawal", Georgia, serif' # live input.css alias of --font-display
  tajawal: '"Tajawal", system-ui, -apple-system, sans-serif'
  # Excluded from active fonts parity: dead --font-cairo (static/css/input.css:11; fenced in Section 7)
radii:
  card: "0.875rem"
  modal: "1.25rem"
motion:
  ease_out_expo: "cubic-bezier(0.19, 1, 0.22, 1)"
---

# 1. Visual Theme & Atmosphere

> Reading this as: a daylight Arabic RTL bridal and fine-fabric atelier storefront paired with a quiet staff operations dashboard (`durrattarim.com`, درة تريم, سوق الفتح، تريم، وادي حضرموت، اليمن), priced in dual SAR/YER via `StoreSettings.sar_to_yer_rate` (default `410`), dial ENERGY 1 / RHYTHM 2 / MOTION 2.

Dials map directly to `static/css/animations.css`: `.reveal` with `.stagger-1`..`.stagger-8` (`0.03s` to `0.24s`), `.fav-pop` / `.fav-burst` on favorite toggles, and native `<dialog class="atelier-modal">` `@starting-style` transitions. Core user moments: a `375x812` shopper comparing dual SAR/YER prices and saving favorites before tapping a pre-filled WhatsApp inquiry, and male staff validating or recovering from a failed `<dialog>` save in `/dashboard/`.

Key decisions (`R-31`):
- Palette (`R-29`): Lavender-white daylight canvas (`#f7f3fa`), deep plum-ink (`#1f1629`), royal violet (`#6b4c8c`), and restrained gold rules (`#b88928`) echo the gold crest without tinting fabric hues.
- Typography (`R-06`): `El Messiri` gives display headings editorial contrast; `Tajawal` keeps dense RTL UI and dual pricing legible.
- Rhythm (`R-05`): Alternating `bg-surface` / `bg-background` bands separated by `1px` hairlines organize long-scroll sections without nested borders.
- Radius, spacing & cards (`R-11`, `R-12`): Generous padding (`py-14 md:py-20` storefront, `py-8 md:py-12` dashboard) and flat `.atelier-card` surfaces (`0.875rem` radius, `1px` hairline) prevent shadow clutter and border-radius drift.
- Icons & media (`R-04`, `R-17`, `R-18`, `R-23`, `R-36`, `R-38`, `R-39`): Monochrome inline SVGs (`aria-hidden="true"`) and uncropped WebP photos with local SVG fallbacks avoid emojis, fake stats, stock placeholders, and broken frames.
- Motion & theme (`R-19`, `R-21`, `R-34`): Transform/opacity curves under `--ease-out-expo` respect `prefers-reduced-motion: reduce`. Light-mode-only (`theme.js` commented out in `templates/base.html`) preserves daylight embroidery color accuracy.
- Originality (`R-30`): Structure and voice serve the local WhatsApp-concierge atelier workflow, not generic e-commerce clones.

# 2. Color Palette & Roles

`static/css/input.css` defines brand tokens; `templates/partials/theme-variables.html` overrides `:root` (and dormant `html.dark`) from `StoreSettings`. Unused `input.css` aliases (`text`, `text_muted`, etc.) are mirrored in frontmatter solely for 1:1 CSS audit parity; never consume `var(--color-text-muted)` as muted ink because it resolves to full `#1f1629`. `static/css/animations.css` `:root` defines **5** custom properties: `--ease-out-expo` plus the 4 `surface_vars` (`--surface-border`, `--surface-border-hover`, `--surface-shadow`, `--surface-shadow-hover`); modal `::backdrop` styles are raw declarations inside `dialog.atelier-modal` (Section 4), not custom properties. Always use `var(--color-secondary)` / `var(--color-primary)` inside `color-mix()`; never hardcode `#1f1629`.

Role scoping (`R-29`): `--color-rose-*` exclusively for Favorites and `.fav-burst`; `--color-instagram*` / `--color-tiktok` exclusively for social links (`templates/partials/social_links.html`, included in `footer.html` and `contact.html`); `--color-gold` (`#b88928`) for thin hairlines, logo frame, active-row bars, and dark-background accents.

Validation & dark mode (`R-21`, `R-25`, `R-34`): `StoreSettings` checks hex syntax only (`catalog/models.py`) and skips `full_clean()` in `save()`; enforce `>=4.5:1` body and `>=3.0:1` UI contrast on save. Keep `theme.js` disabled until every storefront and `/dashboard/` view passes contrast and photo-fidelity audits. Dormant dark pairs: `#efe8f7` on `#140d1c` (`15.90:1`), `#efe8f7` on `#1e1429` (`14.79:1`), `#c9a7eb` on `#1e1429` (`8.60:1`).

Ratios below use unrounded sRGB compositing:

| Foreground / Background Pair | Contrast | Status & Permitted Role |
|---|---|---|
| `#1f1629` on `#ffffff` / `#f7f3fa` | `17.43:1` / `15.90:1` | AAA; primary headings and body copy |
| `#1f1629/75` on `#ffffff` / `#f7f3fa` | `7.71:1` / `7.33:1` | AAA; secondary descriptions and helper text |
| `#1f1629/65` on `#ffffff` / `#f7f3fa` | `5.43:1` / `5.23:1` | AA floor for readable captions and YER estimates |
| `#1f1629/60` on `#ffffff` / `#f7f3fa` | `4.59:1` / `4.45:1` | AA pass on pure `#ffffff` only; fails `4.5:1` on `#f7f3fa`; `product_card.html` category caption still fails the `12px` Arabic floor (`text-[11px]`, `R-06`) |
| `#1f1629/50` on `#ffffff` / `#f7f3fa` | `3.35:1` / `3.28:1` | Fails normal-text AA on both; never use for essential labels |
| `#1f1629/45` on `#ffffff` / `#f7f3fa` | `2.90:1` / `2.84:1` | Fails AA on both; placeholder debt tracked in Section 7 |
| `#6b4c8c` on `#ffffff` / `#f7f3fa` | `6.91:1` / `6.31:1` | AA pass; brand links, active nav, SAR prices |
| `#a974c4` on `#ffffff` / `#1f1629` | `3.51:1` / `4.96:1` | Non-text accents (`>=3:1`) or dark surfaces only |
| `#b88928` on `#ffffff` / `#f7f3fa` / `#1f1629` | `3.16:1` / `2.88:1` / `5.52:1` | Hairlines, emblem, dark backgrounds, or `>=24px` bold numerals on `#ffffff` |
| `#f6efe0` on `#1f1629` | `15.22:1` | AAA; eyebrows and captions on dark banners |
| `#ffffff` on `#1fa855` | `3.09:1` | Fails `4.5:1` (`R-25`); icon or large text only |
| `#1f1629` on `#1fa855` | `5.64:1` | AA pass on WhatsApp green fill |
| `#ffffff` on `#15803d` / `#047857` | `5.02:1` / `5.48:1` | Normative AA green CTA fills (or `bg-whatsapp/8 text-emerald-800`) |
| `#ffffff` on `bg-instagram-gradient` (`#f58529` / `#dd2a7b` / `#8134af`) | `2.54:1` / `4.48:1` / `6.90:1` | Fails `4.5:1` AA at start & mid stops (`social_links.html` fenced in Section 7) |
| `#059669` / `#d97706` on `#ffffff` | `3.77:1` / `3.19:1` | Borders/icons only; pair small text with `text-emerald-800` / `text-amber-800` on `-50` tints |
| `#dc2626` / `#2563eb` on `#ffffff` | `4.83:1` / `5.17:1` | AA pass; error and info text or borders |

# 3. Typography Rules

`templates/partials/head.html` loads `El Messiri` (`500`, `600`, `700`; fallback `"Tajawal", Georgia, serif`) and `Tajawal` (`400`, `500`, `700`, `800`; fallback `system-ui, -apple-system, sans-serif`) via `<link rel="stylesheet">` with `preconnect` and `display=swap`. `static/css/input.css` also defines duplicate alias `--font-el-messiri` (same stack as `--font-display`) and unused `--font-cairo` (tracked in Section 7).

| Role | Class | Scale & Weight | Anchor |
|---|---|---|---|
| Banner / Product slide `h2` | `font-display` | `text-2xl` to `lg:text-4xl` / `text-3xl` to `lg:text-5xl`, `font-bold` | `featured_slider.html` |
| Page `h1` eyebrow | `font-display` | `text-lg sm:text-xl`, `font-bold` (inverted vs `h2`; Section 7) | `featured_slider.html` |
| Brand wordmark | `font-display` | `text-xl md:text-2xl`, `font-bold`, `tracking-tight` | `header.html` |
| Card title / Nav / CTA | `font-tajawal` | `text-xs` to `text-sm`, `font-bold` | `product_card.html`, `header.html` |
| SAR prices / KPIs | `font-tajawal` | `font-extrabold`, `tabular-nums` | `product_card.html`, `featured_slider.html`, `product_details.html`, `dashboard/` |
| Technical identifiers | `font-mono` | `text-xs` norm, `dir="ltr"`, `tabular-nums` | `500.html`, `product_details.html` slug, `dashboard/logs.html` UUIDs/IPs/tracebacks, `dashboard/` slugs |
| Readable Arabic floor | `font-tajawal` | `12px` (`text-xs`) minimum norm | Legacy debt in Section 7 |

Apply `tabular-nums` to prices and counts, and `dir="ltr"` with `spellcheck="false"` to email, phone, URL, slug, and hex fields. Avoid negative or wide letter-spacing on Arabic body copy (`tracking-tight` in `header.html` and `tracking-wide` across 31 templates apply to display wordmarks/short labels only; never widen cursive joins). Avoid em dash (`U+2014`, `R-02`), buzzwords (`R-16`), generic CTAs (`R-15`), and filler FAQs (`R-28`).

Bifurcated Arabic voice: feminine imperatives/pronouns on storefront (`ابحثي`, `تصفحي`, `استكشفي`, `اختاري`, `تواصلي`, `تودين`); masculine on `/dashboard/` and `/admin/` (`اختر`, `ارفع`, `اتركه`, `تأكد`, `يمكنك`, `هل أنت متأكد`). Phrases like `تواصل معنا` (`footer.html`) and `تواصل عبر واتساب` (`base.html`) read as verbal nouns/headings (optional feminine polish only).

# 4. Component Stylings

- Header (`templates/partials/header.html`, `R-24`): Fixed `z-50` bar where `h-0.5` (`2px`) + `h-17.5` (`70px`) = `72px` mobile (`pt-18`), and `2px` + `lg:h-19.5` (`78px`) = `80px` desktop (`lg:pt-20`). Uses `bg-surface/95 backdrop-blur-subtle` (`12px` blur), gains `shadow-sm` past `scrollY > 24`, displays uncropped logo (`width="34" height="45"`, `h-10 lg:h-11 w-auto object-contain`, WebP + PNG fallback), and links live routes only.
- Cards & media ratios (`R-12`, `R-40`): `.atelier-card` uses `var(--color-surface)`, `1px solid color-mix(in srgb, var(--color-secondary) 10%, transparent)`, and `0.875rem` radius. Declare explicit `width`, `height`, and meaningful `alt` on every content image/iframe: product card `aspect-square` (`600x600`, `loading="lazy"`), product gallery `aspect-3/4`, hero product `aspect-4/5` (`800x1000`), category card `aspect-4/5` (`600x750`), hero banner `aspect-16/9 md:aspect-21/9` (`1600x760`; slide 1 `fetchpriority="high"`, never lazy), hero background `1920x1080` (`opacity-35`).
- Non-slop retained structures (`R-05`, `R-09`, `R-31`): `templates/index.html` retains `01`/`02`/`03` to explain non-cart WhatsApp concierge ordering. `templates/partials/footer.html` retains its 4-column real Tarim task layout. Badges carry factual labels only.
- Toasts & floating WhatsApp (`templates/base.html`): Messages sit at `top-22 left-1/2 -translate-x-1/2 z-60` (`border-s-4`, `role="alert"`, `aria-live="polite"`). Floating WhatsApp sits at `end-5 bottom-5 z-40` (`h-13 w-13 rounded-full`).
- Native `<dialog>` geometry (`static/css/animations.css`, `static/js/dashboard-modals.js`): `dialog.atelier-modal` widths are `44rem` default, `30rem` `sm`, `54rem` `lg`; `max-height: min(90dvh, 860px)`, `border-radius: 1.25rem`, `overscroll-behavior: contain`. Raw `::backdrop` declarations: `background-color: color-mix(in srgb, var(--color-secondary) 44%, transparent); backdrop-filter: blur(4px)`.
- Hover & tables: Use `.atelier-hover` (`0.24s`), `.atelier-row-hover`, `.atelier-action-btn`, `.atelier-thumb-hover` (`scale(1.045)`). Avoid new `box-shadow` transitions on dense lists. Wrap `/dashboard/` tables in an overflow `role="region"` with Arabic `aria-label`; stack as cards below `768px`.
- Carousel baseline: `featured_slider.html` `[role="tablist"]` dots lack `role="tab"`/`aria-controls`, and `static/js/slider.js` (`6500ms` autoplay, RTL arrow/`Home`/`End`, roving `tabindex`) emits `aria-current` instead of `aria-selected` (fenced in Section 7).

## Interactive State Matrix (`R-03`, `R-26`, `R-27`, `R-32`, `R-39`)

| Control / Pattern | Default | Hover / Focus | Active / Open | Loading / Busy | Disabled | Error / Empty | Keyboard & A11y |
|---|---|---|---|---|---|---|---|
| Primary / Secondary button | `min-h-11`, `rounded-xl`, `cursor: pointer`, native `<button>`/`<a>` | Explicit property transition, `focus-visible:ring-2` | Subtle press state | `animations.js` locks width, `aria-busy="true"`, `[data-submit-spinner]`; `dashboard-modals.js` `handleModalFormSubmit` locks width, sets `aria-busy="true"` / `cursor-wait` (no `[data-submit-spinner]`) | `disabled`, `cursor: not-allowed`, muted | `z-60` toast or inline message | `Tab`, `Enter`, `Space`, Arabic label |
| Form inputs (`<input>`, `<select>`, `<textarea>`) | Visible `<label>`, `min-h-11`; Yemeni `70/71/73/77/78` & Saudi `05` phones, email, slug, hex use `dir="ltr"` `spellcheck="false"` | Border shifts to primary, focus ring visible | Editing caret | Read-only during submit | `disabled`, `cursor: not-allowed` | `422` inline text, `aria-invalid="true"`, `aria-describedby`, `border-red-500`, focus first invalid | Native label association, clear error announcements |
| Favorite toggle | Heart icon (`rose` only when saved), `h-11 w-11` | Hover tint, visible ring | `.fav-pop` / `.fav-burst` | `inFlight` ID `Set` (`animations.js`) blocks double-submit | N/A (not `disabled`; early return while in flight) | Rollback optimistic state; honor auth redirect | `aria-pressed`, feminine Arabic `aria-label` |
| Dashboard `<dialog>` | Closed; native `showModal()` | Trigger focus ring | `closedby="any"` or `"closerequest"`, `autofocus` inside | `جاري تحميل التفاصيل…` shell | N/A | `showErrorShell()` shows retry/close on GET failure; `handleModalFormSubmit` calls `showErrorShell(..., '')` (wipes draft, close only; fenced in Section 7) | `Escape` closes; focus returns to trigger; omit `role="dialog"`/`aria-modal` |
| Carousel (`[role="tablist"]`) | Autoplay `6500ms` (normative pause toggle `>5s`) | Dot hover/focus ring | `role="tab"`, `aria-selected`, `aria-controls` | Progressive slide decode | Pause button disables timer | Single slide hides controls | RTL `ArrowLeft`/`ArrowRight`, `Home`, `End`, roving `tabindex` |
| Lists, tables & images | Populated rows/cards; explicit `width`/`height` | `.atelier-row-hover` / `.atelier-thumb-hover` | Selected row/card | Skeleton only if geometry shifts | N/A | `لا توجد تصنيفات حالياً` + recovery link; `onerror` SVG fallback | `role="region"` table scroll; descriptive `alt` |
| Mobile drawer (`[data-mobile-toggle]`) | `#mobile-menu` `hidden`; menu SVG shown | Hover tint, `focus-visible:ring-2` | Drawer open; `body` `overflow-hidden`; close SVG shown | N/A | N/A | Link click closes drawer | `aria-expanded`, `aria-controls`, `Escape` closes & restores focus to toggle |
| Accordions (FAQ & product details) | Panel `hidden`; chevron upright | `hover:bg-background/60`, `ring-inset` | Panel shown; chevron `rotate-180` | N/A | N/A | Guard empty FAQ container (`{% if faqs %}`) | `<button>`, `aria-expanded`, `aria-controls` |

# 5. Layout Principles

Container: `mx-auto max-w-7xl px-4 sm:px-6 lg:px-8`. Landmarks (`templates/base.html`, `R-39`): `<html lang="ar" dir="rtl" class="scroll-smooth">`, skip link (`z-70`), unique `<title>`, `<header>`, `<main id="main-content" class="min-h-screen pt-18 lg:pt-20">`, and `<footer>`. Cadence: `py-14 md:py-20` storefront, `py-8 md:py-12` dashboard. Use logical utilities (`ms-*`, `me-*`, `ps-*`, `pe-*`, `start-*`, `end-*`, `text-start`, `border-s-*`; exception: centered toast `left-1/2 -translate-x-1/2`).

# 6. Depth & Elevation

Layer via `bg-background` vs `bg-surface` and `1px` hairlines before shadows (`R-12`). Keep focus glow to `1-2` active rings (`R-13`). Standardize motion on `--ease-out-expo` with SSR-safe `html.js-reveal` (`R-19`). Cap active `backdrop-filter` elements at `<=2` per viewport (`R-10`). Z-index scale: `0` base, `10` sticky `<thead>` (`SKILL.md`), `20` sticky page sub-bars, `40` floating WhatsApp, `50` fixed header, `60` toasts, `70` skip link, top-layer `<dialog>`.

# 7. Do's and Don'ts

Do: bind colors to `var(--color-*)` (`R-25`); ship real Arabic data and local SVG/WebP fallbacks (`R-17`, `R-23`, `R-24`, `R-38`); enforce feminine storefront / masculine dashboard voice; keep GTM host-gated to `durrattarim.com` with `j.async=true` (`R-40`).
Don't: hardcode `#1f1629` in `color-mix()`; enable `theme.js` unaudited (`R-21`, `R-34`); use `transition-all`, unmeasured Web Vitals, or script-patched CSS (`R-33`, `R-40`); add `user-scalable=no` / `maximum-scale=1` (`R-39`); ship em dash (`U+2014`), buzzwords, fake testimonials, or dead controls (`R-02`, `R-16`, `R-18`, `R-26`).

## Known Baseline Violations (NOT Compliant Precedent)

> Fix these when editing the cited file; never copy them into new UI. Rows are anchored by file and selector/symbol (not volatile line counts) so they remain durable across edits. **Sunset rule**: remove each row in the same PR that fixes its cited file; once Section 9 CI checks land, extract any remaining rows to an issue tracker so `DESIGN.md` remains a pure contract. **Comment policy**: non-rendered source comments (Django `{# ... #}`, HTML `<!-- ... -->`, CSS `/* ... */`, JS `/* ... */` and `//`) are excluded from rendered-copy `U+2014` scans (`base.html`, `js_imports.html`, `input.css`, and `dashboard-modals.js` header comment).

| File & Anchor | Violation | Normative Fix | Rule |
|---|---|---|---|
| `templates/account/email/email_confirmation_subject.txt` (subject), `email_confirmation_message.html` (`<title>`), `dashboard/index.html`, `dashboard/logs.html`, `dashboard/partials/{product_form,settings_form,user_detail}_modal.html`, `static/js/dashboard-modals.js` (`setFeedback()`) | Rendered em dash (`U+2014`) | Replace with colon, comma, period, or parentheses | `R-02` |
| `favorites.html`, `index.html`, `product_details.html`, `catalog/partials/{empty_hero,featured_slider,product_card}.html` (`product_card.html` at `sm+` where label renders; icon-only `base.html` `[data-whatsapp-float]` passes `3:1` non-text AA) | Normal-size white text on `bg-whatsapp` (`3.09:1`) | `#1f1629` on `#1fa855` (`5.64:1`), white on `#15803d`/`#047857`, or `text-emerald-800` | `R-25` |
| `templates/partials/social_links.html` (rendered in `footer.html` and `contact.html`) | `bg-instagram-gradient text-white` (`2.54:1` start / `4.48:1` mid); off-palette Snapchat amber (`border-amber-300/60 bg-amber-50 text-amber-700`) | Neutral/dark pill with brand icon for Instagram & Snapchat | `R-25`, `R-29` |
| `contact.html` (inline `text-whatsapp` inside `bg-primary/5`), `bg-whatsapp/8 text-whatsapp` (`contact.html`, `footer.html`, `index.html`, `empty_hero.html`, `social_links.html`), `hover:text-whatsapp` (`footer.html`, `contact.html`), `dashboard/logs.html` (`bg-emerald-600 text-surface`) | Foreground/hover green failures: `2.88:1`, `2.84:1` (`#ffffff`) / `2.61:1` (`#f7f3fa`), `3.09:1` / `2.82:1`, and `3.77:1` | Use `text-emerald-800` for green text/hover/icons and `#15803d`/`#047857` for filled buttons | `R-25` |
| Placeholders & muted canvas copy: `header.html`, `search.html` (`/50`: `3.28:1`–`3.35:1`); `login.html`, `register.html`, `account/verification_sent.html`, `dashboard/{categories,featured,logs,products,tickets,users}.html`, `dashboard/partials/product_form_modal.html` (`/45`: `2.84:1`–`2.90:1`); non-placeholder `text-secondary/45` (`dashboard/tickets.html` unassigned label, `dashboard/index.html` `←` glyphs), `text-secondary/55` (`contact.html` optional label, `dashboard/categories.html` `0 منتج`), and `text-secondary/<=60` across storefront, dashboard, and `dashboard-modals.js` | Low-contrast placeholders and muted ink on `#f7f3fa` | Raise placeholder and readable text contrast to `>=4.5:1` (`text-secondary/65` floor on `#f7f3fa`) | `R-25` |
| `featured_slider.html` (banner overlay `via-secondary/45 to-transparent` under `text-gold-soft` and `text-surface/85`) | Fading gradient scrim can fail AA over bright photography | Strengthen scrim behind the full text block to guarantee `>=4.5:1` | `R-25` |
| `catalog/models.py` (`_validate_hex_color`, `StoreSettings.save()`, `sar_to_yer_rate`) | Regex only (sample `#30669c`); `save()` skips `full_clean()`; no rate staleness guard | Validate contrast (`>=4.5:1` / `>=3.0:1`) and stale FX rate | `R-25`, `R-38` |
| `static/css/input.css`, `static/css/animations.css` | Omit base `cursor: pointer`/`not-allowed`/`wait` rules | Add base interactive cursor rules | `R-39` |
| `product_card.html` (`[&_[data-icon-only]]` shrinks `favorite_control.html` `h-11 w-11` to `h-8 w-8` mobile / `h-10 w-10` `sm+`, selection `min-h-8`, WhatsApp `h-8 w-8`/`min-h-9`), `index.html` (`min-h-10` links), `product_details.html` (`[data-share-product]` reading `data-share-url`, related-category link `min-h-10`), `header.html` (nav `py-2`, search `h-8 w-8`, auth `min-h-10`), `footer.html` (quick links `py-0.5`), `500.html`, `contact.html`, `product_grid.html`, `dashboard/*.html` (except `_modal_shell.html`; `dashboard/index.html` has 7 bare inline `<a>` links and includes `_nav.html` `min-h-10` pills), `dashboard/partials/*_modal.html`, `dashboard/logs.html` (`[data-copy-uuid]` `px-2.5 py-1`), `dashboard-modals.js` (`showErrorShell()` `h-10`/`min-h-10`, remove `h-8 w-8`) | Sub-`44px` interactive hit targets | Raise interactive controls to `>=44x44px` (`min-h-11`) | `R-03` |
| `index.html`, `types.html`, `type_products.html`, `product_card.html` (incl. `text-[11px]` caption), `product_details.html` (trust bar), `header.html` (tagline), `dashboard/*.html` (except `_modal_shell.html`, `_pagination.html`, `modal_page.html`), `dashboard/partials/*_modal.html`, `dashboard-modals.js` (uploader), `animations.js` (`initAutoFitSearch` `MIN_FONT_SIZE = 10.5`) | Sub-`12px` Arabic copy (`text-[10px]`, `text-[11px]`, `10.5px`) | Raise readable Arabic floor to `12px` (`text-xs`) | `R-06` |
| `input.css` (unused `--font-cairo`, duplicate `--font-el-messiri`; unused `--color-{text,text-muted,border,border-strong,focus,focus-ring,overlay,success,warning,error,info,rose-800,rose-900,rose-950}` where `border`/`focus` appear only in `catalog/test_theme.py`), `animations.css` (`.glass*` `border-radius: 1rem` vs `.atelier-card` `0.875rem`), `theme-variables.html` / `animations.css` (`html.dark`) | Unused/duplicate tokens (`--color-text-muted` resolves to full ink `#1f1629`, not muted text), radius drift, dormant dark theme | Prune dead tokens or wire real muted tone; align radii; audit dark theme before enabling | `R-06`, `R-11`, `R-21`, `R-34` |
| `featured_slider.html` (page `<h1>` vs slide `<h2>`) | `h1` (`text-lg sm:text-xl`) dwarfed by `h2` (`lg:text-4xl`/`lg:text-5xl`) | Restore clear visual heading hierarchy | `R-39` |
| `templates/index.html` (atelier pillars bar, 1x), `templates/dashboard/_nav.html` (1x), `templates/dashboard/index.html` (2x), SVG path `M5 3v4...` | Generic sparkle icon | Replace with monochrome domain icon or omit | `R-04` |
| `templates/index.html` (FAQ `<section>` around `{% for faq in faqs %}`) | Empty FAQ shell lacks `{% if faqs %}` guard | Guard section render on non-empty `faqs` | `R-27`, `R-28` |
| `templates/partials/footer.html`, `templates/contact.html` | Google Maps `<iframe>` omits `width`/`height` (hidden `0x0` GTM iframe in `base.html` exempt) | Add explicit `width` and `height` attributes | `R-40` |
| `static/css/animations.css` (`.glass*`, `.atelier-hover`, `.atelier-row-hover` inset `-3px` gold bar, `.atelier-action-btn`), `product_card.html`, category cards in `index.html`, `types.html`, `type_products.html` (`hover:shadow-md`) | `box-shadow` transitions on dense lists | Prefer border/transform primitives | `R-12`, `R-19` |
| `header.html`, `favorites.html`, `index.html`, `types.html`, `type_products.html`, `product_details.html` (overlays & lightbox), `catalog/partials/{empty_hero,favorite_control,featured_slider}.html`, `dashboard/{categories,featured,products,tickets,users}.html`, `animations.css` | `backdrop-filter` sprawl exceeds dose cap | Cap active blurs at `<=2` per viewport | `R-10` |
| `templates/product_details.html` (`[data-gallery-lightbox][role="dialog"]`, `z-70`) + `static/js/product-gallery.js` | Non-`<dialog>` lightbox `div` | Migrate to `<dialog class="atelier-modal">` | `R-39` |
| `featured_slider.html` (`aria-label="اعرض الشريحة …"`; banner `استكشفي المزيد` + `←`), `index.html` (`استكشفي جميع المنتجات` + `←`), `empty_hero.html` (CTA `←`) | Masculine imperative on storefront; decorative `←` arrows / generic CTA lacking `R-08` purpose | Use feminine `اعرضي الشريحة`, specific destination CTA, and keep arrows only with stated purpose | Voice, `R-08`, `R-15` |
| `featured_slider.html` (`[role="tablist"]` dots lack `role="tab"`/`aria-controls`; `slider.js` emits `aria-current`, `6500ms` autoplay with no pause/play); `dashboard/logs.html` (`<a href="?tab=...">` wrapped in `role="tablist"`/`role="tab"` with no `tabpanel`) | ARIA `tablist` mismatches & missing pause toggle | Wire proper `tab`/`tabpanel` + pause button; change `logs.html` links to `<nav>` + `aria-current="page"` | `R-32`, `R-39` |
| `templates/base.html` (`[data-whatsapp-float]`) + `static/js/animations.js` (`initWhatsAppFloat()`) | Hidden at `scrollY <= 280` via `opacity-0 pointer-events-none` without `hidden`, `inert`, or `tabindex="-1"`, creating an invisible keyboard `Tab` stop | Add `inert` or `tabindex="-1"` while hidden, removing it on reveal | `R-32`, `R-39` |
| `static/js/animations.js` (`highlightActiveNav()`) | Sets `tabindex="-1"`, `aria-disabled="true"`, and `pointer-events-none` on exact-match active `<a aria-current="page">` nav link | Keep `aria-current="page"` without removing active landmark link from `Tab` order | `R-32`, `R-39` |
| `static/js/dashboard-modals.js` (`handleModalFormSubmit()`) | Non-OK, 500, and network failures call `showErrorShell(..., '')`, replacing `modalBody.innerHTML` and wiping staff form/photo-upload drafts with no retry button | Preserve form DOM/values, render inline error alert, and keep retry/submit intact | `R-27` |
| `templates/500.html` (2, incl. `#copy-error-ref`), `contact.html` (2), `account/email/email_confirmation_message.html` (2), `dashboard/{categories,featured,index,logs,products,settings,tickets,users}.html` (incl. `logs.html` `[data-copy-uuid]` and `index.html` card/error-code links), 10 `dashboard/partials/*_modal.html` (`category_detail`, `category_form`, `featured_detail`, `featured_form`, `product_detail`, `settings_form`, `ticket_detail`, `ticket_form`, `user_detail`, `user_form`), and `static/js/dashboard-modals.js` (`showErrorShell()` `[data-modal-retry]` and footer `[data-modal-close]`) | Interactive `<button>`/`<a>` elements omit `focus-visible:`/`focus:` ring utilities | Add explicit `focus-visible:outline-none focus-visible:ring-2` (or `focus-visible:underline`) states | `R-32` |
| `templates/dashboard/logs.html` (activity `<table>` inside `.atelier-card.overflow-x-auto`) | Scrollable table wrapper omits `role="region"`, Arabic `aria-label`, `tabindex="0"`, and `<768px` stacked card layout | Wrap with `role="region"`, `aria-label`, `tabindex="0"`, and stack rows as cards below `768px` | `R-03`, `R-39` |

`SKILL.md` drift reconciliation (7 items): (1) legacy Taste dials `6 / 3 / 3` vs canonical `ENERGY 1 / RHYTHM 2 / MOTION 2`; (2) phantom `data-modal-open` vs live `data-modal-url` only (`dashboard-modals.js`); (3) `min-h-10`/`min-h-11` vs normative `min-h-11`; (4) `.atelier-hover` `220ms` vs live `0.24s`; (5) `.atelier-thumb-hover` `scale(1.04)` vs live `scale(1.045)`; (6) `.atelier-row-hover` `200ms ease`, `primary/4`, and phantom `opacity-80` to `opacity-100` fade vs live `0.18s`, `primary/4.5%`, and no opacity rule; (7) `.atelier-action-btn` `180ms ease` vs live `0.18s var(--ease-out-expo)`.

Rule legend (source: `antislop/SKILL.md`):
- **Hard Gates**: `R-02` no em dashes; `R-03` mobile + `44px` targets; `R-17`/`R-18`/`R-23`/`R-36`/`R-38` real data/honest placeholders; `R-24` live routes; `R-25` WCAG AA contrast; `R-26` real controls; `R-27` UI states; `R-28` product FAQs; `R-32` keyboard/focus; `R-33` no script patching; `R-34` theme parity; `R-35` click-through evidence; `R-39` semantics/a11y/reduced-motion; `R-40` media/loading perf.
- **Purpose-Gates**: `R-04` domain icons only; `R-06` typography floor; `R-08` purposeful arrows only; `R-09` factual badges; `R-10` `<=2` blurs; `R-12` minimal shadows; `R-13` `1-2` focus glows; `R-19` purposeful motion.
- **Quality Locks**: `R-05` rhythm/layout; `R-11` consistent radii; `R-15` specific CTAs; `R-16` no buzzwords; `R-21` light-mode policy; `R-29` palette cap; `R-30` original design; `R-31` justified decisions.

# 8. Responsive Behavior

Viewport (`templates/partials/head.html`, `R-39`): `width=device-width, initial-scale=1` (pinch-zoom enabled). `375x812` mobile (`R-03`): 2-col products, 3-col categories (`gap-2.5`), drawer nav, stacked `/dashboard/` cards below `768px`, zero overflow. `768px` tablet: 7/5 split hero, 4-col categories, scrollable `role="region"` tables. `1024px` to `1440px`: inline nav/search, 4-col products, `gap-6` inside `max-w-7xl`. Slide 1 stays non-lazy with `fetchpriority="high"`; `prefers-reduced-motion: reduce` suppresses animations globally; never cite unmeasured Web Vitals (`R-40`).

# 9. Agent Consumption Guide

Precedence: live CSS defines current reality for audits; `DESIGN.md` guardrails govern new/edited UI. Repo references: `README.md`, `package.json`, `.github/workflows/ci.yml`, and `.agents/skills/durrat-tarim-dashboard-frontend/SKILL.md` (Section 8: Verification Protocol).

Starter prompt:
> Read `DESIGN.md`, `README.md`, and `.agents/skills/durrat-tarim-dashboard-frontend/SKILL.md` (for `/dashboard/`). Follow `ENERGY 1 / RHYTHM 2 / MOTION 2`, bind colors to `var(--color-*)`, use feminine storefront / masculine dashboard Arabic, remediate any touched row in Section 7, and deliver `R-35` click-through evidence (desktop + `375x812` screenshots, keyboard/focus check, zero overflow, clean console).

Verification & tooling integration contract:
- **One-way integration gap (open repo backlog):** `README.md`, `package.json`, and `.github/workflows/ci.yml` do not yet reference `DESIGN.md` or run automated token/contrast checks.
- **Target CI automation (separate tooling PR):** Extract token-parity (`colors`, `surface_vars`, active `fonts` excluding commented `--font-cairo`, `motion` vs `static/css/input.css` and `animations.css`) and zero-regression checks (rendered `U+2014`, `transition-all`, sub-`12px` Arabic, interactive contrast floors, concurrent viewport blurs) into `scripts/` + `.github/workflows/ci.yml` rather than embedding an unwired parser in Markdown.
- **Required checks today:** Run `npm run build`, `uv run ruff check .`, and `uv run coverage run manage.py test` (see `README.md` and `.github/workflows/ci.yml`).
- **UI delivery gate (`R-35`):** Verify touched flows at `1440x900` and `375x812` (zero horizontal overflow, keyboard focus/Escape order, empty/loading/error states, clean console).
