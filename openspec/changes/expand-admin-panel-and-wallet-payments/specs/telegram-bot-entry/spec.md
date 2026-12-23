# Spec Delta

## MODIFIED Requirements

### Requirement: Command menu
ربات SHALL منوی دستورها را با `/start`، `/plans`، `/status`، `/report` و `/help` ثبت کند.

#### Scenario: Commands registered at startup
- **WHEN** ربات راه‌اندازی می‌شود
- **THEN** منوی دستورها با این پنج دستور ثبت می‌شود

#### Scenario: Commands accepted with bot mention
- **WHEN** دستور با `@botname` فرستاده می‌شود
- **THEN** ربات آن را می‌پذیرد

## ADDED Requirements

### Requirement: Report issue entry points
ربات SHALL برای گزارش مشکل دو نقطهٔ ورود فراهم کند: دستور `/report` و دکمهٔ «گزارش مشکل» در صفحهٔ هر قسمت. انتخاب هر یک کاربر را وارد حالت دریافت متن مشکل می‌کند.

#### Scenario: Report command starts report flow
- **WHEN** کاربر `/report` را می‌زند
- **THEN** ربات از کاربر می‌خواهد متن مشکل را بفرستد

#### Scenario: Episode page has report button
- **WHEN** کاربر صفحهٔ یک قسمت را باز می‌کند
- **THEN** دکمهٔ گزارش مشکل در همان صفحه در دسترس است و گزارش را به همان قسمت مرتبط می‌کند
