# Tasks

## 1. Database migration

- [x] 1.1 Add `cardinal/migrations/022_catalog_codes.sql` creating `catalog_codes` (with `UNIQUE(id, kind)` and `UNIQUE(kind, lower(value))`) and `anime_codes` (composite FK `(code_id, kind)`, `UNIQUE(anime_id, code_id)`, partial unique index for single-select kinds, indexes for lookups) and verify `cardinal migrate` applies cleanly on a fresh database
- [x] 1.2 In the same migration, seed season/status Persian labels and extract distinct existing `source_type`/`age_rating`/`genres`/`themes`/`studios`/creator names into `catalog_codes`, backfill `anime_codes` from current columns (creator name only, `source_type` single link), then drop the old metadata columns and `CHECK` constraints; verify row/selection counts match pre-migration metadata and no anime lost values

## 2. Catalog taxonomy domain

- [x] 2.1 Add code-list helpers (list by kind ordered by `position`, `ensure_codes` with `trim` + `casefold`/Arabic-Persian normalization and `ON CONFLICT` upsert, load/save `anime_codes` with single/multi rules) and verify duplicate values map to one code and single-select kinds keep only one
- [x] 2.2 Update `save_anime` in `features/catalog/metadata.py` to write `anime_codes` from selected values (creator name only, `source_type` multi) instead of free-text columns and verify saving persists links and rejects an extra single-select value
- [x] 2.3 Update `features/catalog/entries.py` (`metadata_pairs`, `channel_hashtags`) to read joined code values and verify catalog output shows the new labels and genre/theme hashtags

## 3. Admin anime form and listing

- [x] 3.1 Update `admin_templates/anime.html` and `admin_content.py` load/save to use picklists (single select for season/status/age rating; creatable multi-select for source type/genres/themes/studios/creators) and verify reopening an edited anime restores its selections
- [x] 3.2 Update the content listing status filter in `admin_content.py` to join through `anime_codes` and verify filtering by status returns the correct anime
- [x] 3.3 Update `admin_templates/anime_detail.html` to render joined values (including creator names without roles) and verify the detail page shows selections

## 4. Code list management page

- [x] 4.1 Add `/content/codes` routes and template for the eight kinds with add, rename, reorder, and guarded delete, and verify rename propagates to linked anime while deleting an in-use code is blocked with a message
- [x] 4.2 Add a link to the codes page from the content section and verify the content nav item stays active on that page

## 5. Model-assisted translation

- [x] 5.1 Add `POST /content/translate` using `model_request` with a translation prompt that treats input as data and returns only translated text; verify it returns translated text and returns an error without touching state when the model is unconfigured
- [x] 5.2 Add translate buttons and JS (AJAX with CSRF, spinner, direct overwrite, inline error) to `anime.html` for title→Persian/English (source `title_original`, fallback `title_en`) and English synopsis→Persian; verify fields fill on success and stay unchanged on error

## 6. Documentation and integration

- [x] 6.1 Update `README.md` to describe code lists, inline creation, the codes management page, and translation buttons, and verify the documented flows match the UI
- [ ] 6.2 Run an end-to-end manual pass (migrate, create anime with a new typed genre, edit, manage codes, translate title and synopsis) and verify all spec scenarios pass
