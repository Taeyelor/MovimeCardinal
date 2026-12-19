ALTER TABLE anime_deletions ADD COLUMN manual_step text;
ALTER TABLE telegram_publications ADD COLUMN catalog_keyboard jsonb
    CHECK (catalog_keyboard IS NULL OR jsonb_typeof(catalog_keyboard) = 'object');
