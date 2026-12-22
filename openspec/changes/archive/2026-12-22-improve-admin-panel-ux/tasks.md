# Tasks

## 1. Visual rhythm and typography

- [x] 1.1 Add scoped `:where()` vertical-rhythm rules inside `.card` in `cardinal/admin_static/admin.css`; verify existing overrides (`.panel-heading`, `.notice`, `.queue-card p`, `.review-actions p`, `.plan-row`, `.search-form`) still win by checking computed margins in a browser
- [x] 1.2 Add `dl/dt/dd` styling for destination lists; verify `publication.html` destinations render as a spaced list without browser default indentation
- [x] 1.3 Verify pages with multiple paragraphs/subheadings (`subscriptions`, `admin_payments`, `anime_rss`, `render_settings`, `publication`, `anime_delete`) show clear spacing at desktop and mobile widths

## 2. Navigation highlighting

- [x] 2.1 Change the users nav section to `subscriptions.` and implement longest-prefix active selection in `base.html`; verify gift preview/confirm highlight «کاربران» and sales/payments highlight only their own item
- [x] 2.2 Verify content subpages (anime edit, episode, anime_rss, render_settings) highlight «محتوا» and publication pages highlight «انتشار»

## 3. Live status updates and accessibility

- [x] 3.1 Emit a `data-live-active` marker on live blocks in `content.html` and `episode.html` only when a related job is `pending`/`running`, and make `progress.js` poll only when an active block exists; verify polling stops when no job is active
- [x] 3.2 Add separate live blocks for the episode status badge and review controls in `episode.html` (keeping `<video>` outside) and add `aria-live="polite"` to live blocks; verify review controls appear without manual refresh when render completes
- [x] 3.3 Verify in the browser network panel that polling runs while a job is active and stops after it finishes

## 4. Grouped anime form

- [x] 4.1 Wrap anime form fields into labeled `<fieldset>` sections in `anime.html`; verify all field names are unchanged and the form still saves via POST
- [x] 4.2 Verify the grouped form renders correctly on desktop and mobile and existing validation (required fields, glossary JSON) still works

## 5. Duplicate-submission protection and feedback

- [x] 5.1 Add `cardinal/admin_static/forms.js` to guard POST form submission (prevent double submit, disable submitter after the submit tick, set `aria-busy`) and include it in `base.html`; verify a button's `name/value` (e.g., `action=approve`) is still sent
- [x] 5.2 Verify double-clicking a mutating action (approve, gift confirm, publication request) sends one request and shows success/error feedback

## 6. Terminology and badges

- [x] 6.1 Centralize state labels in `ui.html` and reuse them in `content.html` filters and badges; verify filter and badge show identical Persian labels for the same state
- [x] 6.2 Add a readable fallback for unknown state values («وضعیت نامشخص» with raw value as `title`) and verify it renders
- [x] 6.3 Add `.badge.count` (no status dot) and apply it to the payments queue count in `admin_payments.html`; verify the count renders without a dot

## 7. Media preview and self-hosted assets

- [x] 7.1 Add `target="_blank" rel="noopener"` to rendition file links in `episode.html`; verify the file opens in a new tab and the review page stays open
- [x] 7.2 Add self-hosted Vazirmatn woff2 under `admin_static/fonts/`, an `@font-face` rule in `admin.css`, and a fallback stack; verify the font loads from the panel origin without a CSP violation
- [x] 7.3 Add a favicon SVG and `theme-color` meta in `base.html`; verify the favicon loads under CSP
- [x] 7.4 Extend `package-data` in `pyproject.toml` for fonts and SVG; verify a built package/image includes the new static assets

## 8. Integration verification

- [x] 8.1 Run the panel locally and walk through every page (login, home, content, anime edit, episode, publication, subscriptions, sales, payments, intake, anime_rss, anime_delete, render_settings, gift preview/confirm) at desktop and mobile widths; verify no console/CSP errors and all spec scenarios hold
- [x] 8.2 Run `openspec validate improve-admin-panel-ux --strict` and verify it passes

## Workflow follow-up

- Archive the change with `openspec archive improve-admin-panel-ux` after implementation and review are complete.
- Verify the archived specs.
