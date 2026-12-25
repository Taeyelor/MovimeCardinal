# telegram-bot-entry Specification

## Purpose

راهنمای ورود و تعامل اولیهٔ کاربر در ربات تلگرام: صفحهٔ ورود، فهرست انیمه‌های فعال، منوی دستورها، راهنما و نمایش وضعیت اشتراک.

## Requirements

### Requirement: Start landing for direct users
ربات SHALL هنگام `/start` بدون دیپ‌لینک صفحهٔ ورود با خوش‌آمد و راه‌های شروع نمایش دهد.

#### Scenario: Direct start shows landing
- **WHEN** کاربر بدون دیپ‌لینک `/start` می‌زند
- **THEN** ربات پیام خوش‌آمد و دکمهٔ «مشاهدهٔ انیمه‌ها» را نشان می‌دهد

#### Scenario: Deep link still opens anime
- **WHEN** کاربر لینک `start=anime_<id>` را باز می‌کند
- **THEN** ربات مستقیم نمای همان انیمه را نشان می‌دهد و صفحهٔ ورود را نشان نمی‌دهد

#### Scenario: Plans button only when selling
- **WHEN** فروش اشتراک فعال است
- **THEN** دکمهٔ «پلن‌های اشتراک» در صفحهٔ ورود نمایش داده می‌شود
- **AND** وقتی فروش غیرفعال است این دکمه نمایش داده نمی‌شود

### Requirement: Active anime list
ربات SHALL فهرست انیمه‌های فعال دارای حداقل یک قسمت منتشرشده را برای مرور نمایش دهد.

#### Scenario: List shows only active anime with published episodes
- **WHEN** کاربر «مشاهدهٔ انیمه‌ها» را می‌زند
- **THEN** ربات فقط انیمه‌های فعال با حداقل یک قسمت منتشرشده را نشان می‌دهد

#### Scenario: Selecting an anime opens catalog
- **WHEN** کاربر یک انیمه را از فهرست انتخاب می‌کند
- **THEN** ربات نمای همان انیمه را نشان می‌دهد

#### Scenario: Empty list
- **WHEN** هیچ انیمهٔ فعالی با قسمت منتشرشده وجود ندارد
- **THEN** ربات پیام مناسب نشان می‌دهد

### Requirement: Command menu
ربات SHALL منوی دستورها را با `/start`، `/plans`، `/status`، `/report` و `/help` ثبت کند.

#### Scenario: Commands registered at startup
- **WHEN** ربات راه‌اندازی می‌شود
- **THEN** منوی دستورها با این پنج دستور ثبت می‌شود

#### Scenario: Commands accepted with bot mention
- **WHEN** دستور با `@botname` فرستاده می‌شود
- **THEN** ربات آن را می‌پذیرد

### Requirement: Help command
ربات SHALL با `/help` راهنمای کوتاه نحوهٔ دریافت قسمت، تست رایگان، اشتراک و پرداخت، و حذف پیام پس از ۶۰ ثانیه را نمایش دهد.

#### Scenario: Help command
- **WHEN** کاربر `/help` می‌زند
- **THEN** ربات راهنمای کوتاه را نشان می‌دهد

### Requirement: Subscription status command
ربات SHALL با `/status` وضعیت اشتراک فعال و سهمیهٔ آزمایشی کاربر را نمایش دهد.

#### Scenario: Active subscription
- **WHEN** کاربر اشتراک فعال دارد
- **THEN** ربات تاریخ پایان اشتراک را نشان می‌دهد

#### Scenario: No subscription, trial available
- **WHEN** کاربر اشتراک فعال ندارد و تست را مصرف نکرده است
- **THEN** ربات می‌گوید یک قسمت آزمایشی رایگان دارد

#### Scenario: No subscription, trial used
- **WHEN** کاربر اشتراک فعال ندارد و تست را مصرف کرده است
- **THEN** ربات می‌گوید سهمیهٔ آزمایشی مصرف شده است

#### Scenario: Plans shortcut when selling
- **WHEN** اشتراک فعال نیست و فروش فعال است
- **THEN** دکمهٔ «پلن‌ها» زیر پیام نمایش داده می‌شود

### Requirement: Report issue entry points
ربات SHALL برای گزارش مشکل دو نقطهٔ ورود فراهم کند: دستور `/report` و دکمهٔ «گزارش مشکل» در صفحهٔ هر قسمت. انتخاب هر یک کاربر را وارد حالت دریافت متن مشکل می‌کند.

#### Scenario: Report command starts report flow
- **WHEN** کاربر `/report` را می‌زند
- **THEN** ربات از کاربر می‌خواهد متن مشکل را بفرستد

#### Scenario: Episode page has report button
- **WHEN** کاربر صفحهٔ یک قسمت را باز می‌کند
- **THEN** دکمهٔ گزارش مشکل در همان صفحه در دسترس است و گزارش را به همان قسمت مرتبط می‌کند
