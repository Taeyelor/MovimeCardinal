# Spec Delta

## ADDED Requirements

### Requirement: Direct-link manual episode intake
سیستم SHALL به اپراتور اجازه دهد قسمت را با یک لینک مستقیم HTTP(S) ثبت کند تا سیستم آن را با همان خط لولهٔ دانلود و پردازش وارد کند؛ لینک غیر HTTP(S) و انتخاب هم‌زمان لینک مستقیم با magnet یا فایل ویدیوی ورودی رد می‌شود.

#### Scenario: Episode registered with direct link
- **WHEN** اپراتور برای یک انیمه شمارهٔ قسمت و لینک مستقیم HTTP(S) را ثبت می‌کند
- **THEN** سیستم قسمت را با منبع دانلود مستقیم ثبت می‌کند، دانلود را آغاز می‌کند و پس از اتمام، خط لولهٔ پردازش ادامه می‌یابد

#### Scenario: Direct link without a video file extension
- **WHEN** فایل دانلودشده از لینک مستقیم پسوند ویدیویی شناخته‌شده ندارد
- **THEN** سیستم بزرگ‌ترین فایل دانلودشده را بررسی می‌کند و در صورت داشتن استریم ویدیو آن را به‌عنوان منبع قسمت می‌پذیرد و در غیر این صورت خطای قابل پیگیری ثبت می‌کند

#### Scenario: Invalid direct link rejected
- **WHEN** اپراتور نشانی غیر HTTP(S) را به‌عنوان لینک مستقیم وارد می‌کند
- **THEN** سیستم ثبت قسمت را رد می‌کند و خطای قابل فهم نشان می‌دهد

#### Scenario: Conflicting download sources rejected
- **WHEN** اپراتور هم‌زمان لینک مستقیم و لینک magnet یا فایل ویدیوی ورودی را ارائه می‌کند
- **THEN** سیستم ثبت قسمت را رد می‌کند و خطای انتخاب یک منبع را نشان می‌دهد

### Requirement: Uploaded subtitle for downloaded episodes
سیستم SHALL زیرنویس ASS یا SRT آپلودی اپراتور را که هنگام ثبت قسمت دانلودی (magnet یا لینک مستقیم) ارائه می‌شود همراه قسمت نگه دارد و در مرحلهٔ intake به‌جای استخراج زیرنویس داخلی ویدیو از آن استفاده کند.

#### Scenario: Uploaded subtitle used after download
- **WHEN** اپراتور قسمت را با لینک magnet یا لینک مستقیم و یک فایل زیرنویس ASS یا SRT آپلودی ثبت می‌کند
- **THEN** پس از اتمام دانلود، مرحلهٔ intake همان زیرنویس آپلودی را برای ادامهٔ پردازش به کار می‌برد

#### Scenario: Downloaded episode without uploaded subtitle
- **WHEN** قسمت دانلودی بدون زیرنویس آپلودی ثبت شده است
- **THEN** سیستم مانند قبل زیرنویس را از استریم softsub داخلی ویدیو استخراج می‌کند

## MODIFIED Requirements

### Requirement: Source cleanup after render approval
سیستم SHALL فایل منبعی را که خودش دانلود کرده است (از تورنت یا لینک مستقیم) پس از تأیید رندر توسط اپراتور حذف کند و فایل‌هایی که اپراتور دستی وارد کرده است را حذف نکند.

#### Scenario: Approved episode source removed
- **WHEN** اپراتور رندر قسمتی با منبع دانلودشده توسط سیستم را تأیید می‌کند
- **THEN** سیستم فایل منبع دانلودشده را حذف می‌کند

#### Scenario: Direct-download source removed
- **WHEN** اپراتور رندر قسمتی را که منبع آن از لینک مستقیم دانلود شده است تأیید می‌کند
- **THEN** سیستم فایل منبع دانلودشده را حذف می‌کند

#### Scenario: Manual source retained
- **WHEN** منبع قسمت فایلی است که اپراتور دستی وارد کرده است
- **THEN** سیستم پس از تأیید رندر آن فایل را حذف نمی‌کند

#### Scenario: Rejected render keeps source
- **WHEN** رندر رد می‌شود و اپراتور درخواست رندر مجدد می‌دهد
- **THEN** فایل منبع برای رندر مجدد در دسترس می‌ماند
