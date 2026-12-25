# Spec Delta

## ADDED Requirements

### Requirement: Bulk publication selection controls

فهرست انتشار SHALL کنترل انتخاب چندگانه، انتخاب همهٔ موارد واجد شرایط همان صفحه، شمارندهٔ انتخاب، و دکمهٔ اقدام گروهی را با دسترس‌پذیری و بدون اتکای صرف به JavaScript فراهم کند.

#### Scenario: Select all chooses eligible rows only

- **WHEN** اپراتور کنترل انتخاب همه را در فهرست انتشار می‌زند
- **THEN** فقط قسمت‌های واجد شرایط همان صفحه انتخاب می‌شوند و موارد غیرفعال یا منتشرشده انتخاب نمی‌شوند

#### Scenario: Selected count and action availability

- **WHEN** اپراتور تعداد انتخاب‌شده‌ها را تغییر می‌دهد
- **THEN** شمارندهٔ موارد انتخاب‌شده به‌روز می‌شود و دکمهٔ اقدام گروهی فقط با داشتن دست‌کم یک مورد واجد شرایط فعال است

#### Scenario: Disabled row reason is accessible

- **WHEN** یک ردیف به دلیل کار فعال، ارسال نامطمئن، یا مانع پیوند کاتالوگ قابل انتخاب نیست
- **THEN** کنترل انتخاب آن غیرفعال است و علت غیرفعال بودن برای فناوری کمکی قابل دریافت است

#### Scenario: Selection works without JavaScript

- **WHEN** JavaScript در دسترس نیست
- **THEN** اپراتور می‌تواند موارد واجد شرایط را با چک‌باکس انتخاب کند و فرم گروهی را ارسال کند و سرور همان قواعد را بررسی می‌کند

### Requirement: Bulk publication confirmation clarity

صفحهٔ تأیید انتشار گروهی SHALL موارد انتخاب‌شده، موارد نامعتبرشده با علت، و اقدام نهایی را روشن و قابل بازگشت نشان دهد و از ارسال دوباره جلوگیری کند.

#### Scenario: Confirmation summarizes selected items

- **WHEN** اپراتور صفحهٔ تأیید انتشار گروهی را باز می‌کند
- **THEN** فهرست موارد انتخاب‌شده و تعدادشان نمایش داده می‌شود

#### Scenario: Newly ineligible items are excluded and explained

- **WHEN** یکی از موارد انتخاب‌شده تا زمان نمایش صفحهٔ تأیید نامعتبر می‌شود
- **THEN** آن مورد از فهرست ثبت نهایی حذف می‌شود و علت نامعتبر شدنش نشان داده می‌شود

#### Scenario: Operator can return to adjust selection

- **WHEN** اپراتور از صفحهٔ تأیید بازمی‌گردد
- **THEN** به فهرست انتشار همان صفحه و فیلتر برمی‌گردد و می‌تواند انتخاب‌ها را اصلاح کند

#### Scenario: Final action prevents duplicate submission

- **WHEN** اپراتور دکمهٔ تأیید نهایی را سریع دو بار می‌زند
- **THEN** فقط یک درخواست ثبت می‌شود و کنترل هنگام ارسال غیرفعال است
