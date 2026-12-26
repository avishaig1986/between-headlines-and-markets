# בין הכותרות לשווקים

תיק מעקב וירטואלי בעברית, עם ממשק סטטי ונתונים בקובצי JSON. הפרויקט למידע בלבד ואינו ייעוץ השקעות; החישוב אינו כולל מסים, דיבידנדים או התאמות לפיצולים.

## הפעלה מקומית

נדרשים Node.js ו־Python 3.12 ומעלה. ב־Windows:

```powershell
cd C:\git\between-headlines-and-markets
npm ci
npm run dev
```

כתובת האתר מופיעה בפלט של Vite. נתוני התצוגה נוצרים אוטומטית לפני הפעלת האתר או בנייה; הריצות גם מאמתות עסקאות ונתונים. בדיקות ובניית production:

```powershell
npm test
npm run build
```

## התיק הראשוני ונתונים חסרים

הוגדרו שש רכישות מתוכננות של 10,000 ₪ וקרן כספית בסכום 40,000 ₪, לפי התאריכים שביקש בעל התיק. הסימולציה משתמשת ביחידות שבריות ואינה מדמה מסחר בפועל. הרכישות ממתינות למחיר היסטורי ולשערי המרה אם נחוצים. כל עוד עסקה קודמת אינה ניתנת לחישוב, לא מוצג שווי כולל או תשואה כנתון ודאי.

בדיקת Yahoo עם מספרי הנייר וסיומת `.TA` לא החזירה נתונים. הקרנות מוגדרות לאחזור מהבורסה באמצעות TASEKit (ראו בהמשך). אין לאחסן או לפרסם נתוני ספק ללא הרשאות מתאימות.

## הזנת מחירים ידנית

אם אין מקור מורשה, אפשר להזין נתונים ב־`config/manual-prices.json`. דוגמה **במחירים שאינם אמיתיים**:

```json
{
  "prices": [
    { "securityId": "5130927", "date": "2026-12-22", "price": "120.50", "currency": "ILS", "quoteUnit": "ILS" },
    { "securityId": "5130927", "date": "2026-12-24", "price": "121.00", "currency": "ILS", "quoteUnit": "ILS" }
  ],
  "fx": []
}
```

מחיר באגורות יש להזין עם `"currency": "ILS", "quoteUnit": "agorot"`; המחיר מומר לשקלים. כל רשומה כוללת את תאריך המחיר האמיתי, לא את תאריך ההקלדה. שער כניסה נבחר ביום העסקה או ביום קודם, לעולם לא אחריו; יש להזין נתון היסטורי מתאים לכל עסקה, ושערים מאוחרים נוספים לצורך מעקב. מחירי עבר חסרים לא יומצאו.

לנייר זר יש להוסיף ל־`fx` למשל `{"from":"USD","date":"2026-12-22","rateToIls":"3.5"}`. הערך הוא שקלים ליחידת מטבע זר. נתונים ידניים ממלאים תאריך חסר; להחלפת תצפית קיימת באותו יום יש להוסיף `"override": true`.

אחרי שינוי קובצי הקלט מריצים `python scripts\update.py` ומרעננים את הדף. מחירי העסקאות ננעלים ביומן לאחר שנמצא מחיר תקין; תיקונם מחייב ביטול עסקה והוספת עסקה חלופית, לא שינוי שקט של נתוני העבר.

## עסקאות נוספות

### ממשק מקומי למפתחים

מתוך תיקיית המאגר, מפעילים את ממשק העסקאות המקומי. ב־PowerShell:

```powershell
python 'scripts\transaction_gui.py'
```

ב־UCRT64 / Git Bash:

```bash
python3 'scripts\transaction_gui.py'
```

נדרשים Python עם Tkinter וסביבת שולחן עבודה. הממשק באנגלית:

1. בלשונית `Buy / sell` בוחרים `Buy` או `Sell` ומזינים תאריך ב־`Trade date` בפורמט `YYYY-MM-DD`. תאריך עתידי מתזמן עסקה; תאריך היום לפי שעון ישראל מופיע כברירת מחדל.
2. בוחרים נייר קיים ב־`TASE security`. להוספת נייר חדש בוחרים `Add a new TASE security...`, ומזינים מספר נייר בן 6–8 ספרות, שם וסוג (`fund`, `stock` או `etf`). יש לוודא את זהות הנייר ואת יחידת המחיר באגורות לפני השמירה.
3. ב־`Specify` בוחרים `amount` לסכום ברוטו בשקלים לפני עמלה, או `units` למספר יחידות. במכירה אפשר לבחור גם `all`, למכירת כל היחידות שיהיו מוחזקות במועד הביצוע. מזינים את הסכום או מספר היחידות בשדה שמתחת, ואת העמלה בשקלים ב־`Fee`; אם אין עמלה, משאירים `0`.
4. לוחצים `Preview and save`, בודקים את הסיכום, כולל המחיר ותאריכו אם הם זמינים, ומאשרים רק אם הפרטים נכונים. `No` מבטל את השמירה. הסכום, העמלה והיחידות בדוגמה דמיוניים: קנייה של `amount` בערך `2500` ועמלה `5` תחייב בסך הכול 2,505 ₪; מכירת `amount` בערך `2500` ועמלה `5` תזכה נטו ב־2,495 ₪.
5. לביטול, פותחים את `Cancel transaction`, בוחרים את העסקה מהרשימה, בודקים את תאריך הביטול ולוחצים `Preview cancellation`. אפשר לבטל עסקה מתוכננת לפני תאריך ביצועה; אי אפשר לתזמן ביטול לעתיד. ביטול עסקה שבוצעה מחייב שחישוב יתר העסקאות יישאר תקין. לא מוחקים את העסקה המקורית.

השמירה מעדכנת את קובצי המאגר ובונה מחדש את נתוני האתר, אך אינה מאחזרת מחירים או דוחפת ל־GitHub. אם מופיעה הודעה שהעסקה נשמרה אך בניית הנתונים נכשלה, אין להזין אותה שוב: יש לבדוק את היומן, להריץ `python 'scripts\update.py'` ולבדוק את השגיאה. אם הנתונים השתנו בין התצוגה המקדימה לאישור, טוענים מחדש ומציגים את העסקה שוב לפני השמירה.

זהו יישום שולחני מקומי בלבד: הוא אינו נכלל באתר המפורסם ואינו פותח ממשק רשת. הוא אינו מערכת הרשאות; כל מי שיש לו גישה למחשב ולקובצי המאגר עשוי להפעיל או לשנות אותו. העסקאות וירטואליות ואינן הוראות לברוקר. כללי התמחור, ההמתנה והדחייה המפורטים בהמשך חלים גם על הממשק.

### Transaction quick start (English)

From the repository root, run `python 'scripts\transaction_gui.py'` in PowerShell or `python3 'scripts\transaction_gui.py'` in UCRT64 / Git Bash. Python with Tkinter and a desktop session are required.

1. Select **Buy** or **Sell**, the date (`YYYY-MM-DD`), and an existing TASE security. For a new one, select **Add a new TASE security...** and provide its verified number, name and type; verify that its quote is in agorot.
2. Select **amount** (gross ILS before fees) or **units**; sales also allow **all** holdings. Enter the value and fee (`0` if none), then choose **Preview and save**. Review the price, date and status before confirming.
3. To cancel, use **Cancel transaction**, select the original trade and choose **Preview cancellation**. A scheduled trade can be cancelled before its date; cancellations cannot themselves be scheduled.
4. The tool saves locally and rebuilds the dashboard; it does not fetch prices or push to GitHub. Refresh prices separately with `python3 'scripts\update.py' --fetch-tase` in UCRT64 / Git Bash, only with the necessary data permissions. Review and push the changed `config` and `data` files to `main` for the scheduled workflow.

These are virtual trades, not broker orders. Future trades use the latest price on or before the trade date, even if stale; missing data leaves them pending. Once due, a trade with insufficient cash or units is rejected permanently, so submit a new trade to try again. If a dashboard rebuild fails after saving, inspect the ledger and rerun the update rather than entering the trade twice.

### שורת הפקודה

ליצירה מהירה של קנייה, מכירה או ביטול בתיק **הווירטואלי**, מריצים:

```powershell
python scripts\transaction.py
```

ב־UCRT64 / Git Bash יש למנוע מ־Bash לפרש את ה־`\` כתו escape, באמצעות מירכאות:

```bash
python3 'scripts\transaction.py'
```

באותו אופן, לרענון מחירים מ־UCRT64 משתמשים ב־`python3 'scripts\update.py' --fetch-tase`.

הכלי באנגלית ומציג שאלות ואישור לפני שמירה:

1. בוחרים `buy`, `sell` או `cancel` ומזינים תאריך `YYYY-MM-DD` (Enter לתאריך הנוכחי בישראל).
2. לקנייה או מכירה מזינים מספר נייר TASE קיים או חדש. לנייר חדש מזינים שם וסוג: `fund`, `stock` או `etf`. יש לוודא מראש את זהות הנייר ואת יחידת המחיר באגורות.
3. קנייה ניתנת להזנה כסכום ברוטו בשקלים (`amount`) או ביחידות (`units`). מכירה ניתנת להזנה גם בתור `all`, למכירת כל היחידות המוחזקות במועד הביצוע. סכום המכירה הוא לפני עמלה; עמלה מוזנת בנפרד.
4. בודקים את הסיכום ומאשרים `y`. לביטול בוחרים את מספר העסקה מהרשימה; אפשר לבטל גם עסקה שתוכננה לתאריך עתידי.

אפשר גם להעביר פרמטרים ללא שאלות על פרטי העסקה. הדוגמאות הבאות ל־UCRT64 / Git Bash משתמשות במספרי נייר, סכומים ותאריך **להמחשה בלבד**; אין להניח שאלו ניירות או עסקאות אמיתיים:

```bash
# Preview a purchase by gross amount.
python3 'scripts\transaction.py' --action buy --security-id 1234567 --amount 2500 --fee 5 --dry-run

# Preview a sale by units, or a future sale of all holdings.
python3 'scripts\transaction.py' --action sell --security-id 1234567 --units 3 --dry-run
python3 'scripts\transaction.py' --action sell --security-id 1234567 --sell-all --date 2030-01-15 --dry-run

# Preview adding a new TASE security and buying it.
python3 'scripts\transaction.py' --action buy --security-id 7654321 --name "Example stock" --type stock --amount 1000 --dry-run
```

להזנת פקודות אלה ב־PowerShell מחליפים `python3` ב־`python`. יש לבחור בדיוק אחת מהאפשרויות `--amount`, `--units` או `--sell-all` (האחרונה למכירה בלבד). אם אין `--date`, התאריך הוא היום בישראל; אם אין `--fee`, העמלה היא `0`. לנייר חדש חייבים לציין גם `--name` ו־`--type` (`fund`, `stock` או `etf`); אין לציין אותם לנייר קיים. הסיכום מציג את פרטי הנייר ואת סטטוס העסקה.

`--dry-run` מציג תצוגה מקדימה בלבד ואינו שומר. לאחר בדיקת הסיכום אפשר להסיר אותו כדי לקבל שאלת אישור, או להשתמש ב־`--yes` במקום `--dry-run` כדי לשמור ללא שאלת אישור. `--yes` מיועד רק לעסקה שאושרה מראש; שתי האפשרויות אינן ניתנות לשילוב. לביטול משתמשים בממשק או במצב האינטראקטיבי. לפירוט כל הפרמטרים מריצים `python3 'scripts\transaction.py' --help`. כמו בממשק, השמירה אינה מאחזרת מחירים או דוחפת ל־GitHub.

For parameterized commands, use the examples above or run `python3 'scripts\transaction.py' --help`. Choose exactly one of `--amount`, `--units` or `--sell-all` (sell only). `--date` defaults to today in Israel and `--fee` to zero. A new security requires `--name` and `--type`; those options are rejected for existing securities. Use `--dry-run` to preview without saving; remove it for a confirmation prompt, or use `--yes` only for an explicitly approved trade. These flags do not place broker orders, fetch prices or push changes.

לפני הזנת עסקה אפשר לרענן נתונים באמצעות `python scripts\update.py --fetch-tase`, בכפוף להרשאות המתאימות. הכלי משתמש במחיר ובשער ההמרה האחרונים שזמינים **ביום העסקה או לפניו**, גם אם הם ישנים; לאחר ביצוע המחיר ויחידות המכירה המחושבות ננעלים. לנייר חדש או למחיר חסר יש להריץ שוב את פקודת האחזור לאחר השמירה. בלי מחיר מתאים העסקה ממתינה, ועסקאות מאוחרות יותר ממתינות גם הן עד להשלמת הנתונים.

תאריך עתידי יוצר עסקה מתוכננת, לא הוראה לברוקר. היא מעובדת בהרצת העדכון הראשונה בתאריך שנבחר או אחריו, לרבות הרצה מקומית, בנייה, push או הרצה מתוזמנת. נייר חדש עם תחילת מעקב עתידית יתחיל להיאחזר במועד תחילת המעקב. מחיר ישן עלול להיבחר גם אם אחזור עדכני נכשל; יש לבדוק את תאריך המחיר ואת התוצאות. אין תמיכה בהפקדות נוספות. עסקאות באותו יום מעובדות לפי סדר יצירתן; יש להזין קודם מכירה שאמורה לממן קנייה באותו יום.

| סטטוס | משמעות ופעולה |
|---|---|
| `scheduled` | העסקה מתוכננת לתאריך עתידי, ועדיין לא חושבו תוצאתה או יחידותיה הסופיות. |
| `pending` | חסר מחיר, שער המרה או שעסקה קודמת ממתינה. יש להשלים את הנתונים ולעדכן שוב; אין להמציא מחיר. |
| `completed` | העסקה חושבה, והמחיר, שער ההמרה ויחידות המכירה המחושבות ננעלו ביומן. |
| `rejected` | עסקה מתוכננת שהגיעה למועדה נדחתה בגלל חוסר מזומן או יחידות. הדחייה נשמרת לצמיתות; העסקאות הבאות ממשיכות, ולניסיון נוסף מזינים עסקה חדשה. עסקה שנדחתה כבר בתצוגה המקדימה אינה נשמרת. |
| `cancelled` | הביטול תועד והעסקה המקורית אינה משתתפת בחישוב; ההיסטוריה מחושבת מחדש. |

העסקאות נשמרות ב־`config/trades.json`, וניירות חדשים או שינויים בתחילת המעקב ב־`config/securities.json`. מחירים נשמרים ב־`data/prices.json`; נתוני התצוגה נוצרים מחדש ב־`data/history.json` וב־`data/dashboard.json`. אין לשנות בשקט מחיר נעול או יחידות מכירה נעולות: לתיקון יש לבטל את העסקה ולהזין עסקה חלופית. הנתונים והיסטוריית Git עשויים להיות ציבוריים, לכן אין להזין פרטים רגישים.

כדי שהאוטומציה ב־GitHub תראה את העסקה, יש לשמור ב־Git ולדחוף ל־`main` את השינויים ב־`config` וב־`data` (כולל `config/securities.json` לנייר חדש). ה־workflow אינו רואה עסקאות שנשמרו רק במחשב המקומי. הוא אינו מבצע מסחר אמיתי.

קובץ JSON של עסקה לדוגמה (עם מחירים להמחשה בלבד):

```json
{
  "id": "example-buy",
  "date": "2026-12-23",
  "order": 10,
  "securityId": "5102876",
  "action": "buy",
  "amountIls": "1000",
  "feeIls": "0"
}
```

לאחר שמירתו מחוץ למאגר, מריצים `python scripts\trade.py C:\path\to\trade.json`. הסקריפט בודק את כל העסקאות לפי תאריך וסדר, מציג את המחיר והשער בפועל ומבקש אישור. `amountIls` הוא סכום לפני עמלה; ניתן להשתמש ב־`units` במקום סכום. מכירה יכולה להשתמש גם ב־`"sellAll": true`. כאשר עסקה מוקדמת ממתינה לנתונים, יש להשלים אותה תחילה כדי לאפשר בדיקת יתרות לאורך כל ההיסטוריה.

ביטול מתועד כרשומה `{"id":"cancel-id","date":"2026-12-26","order":2,"action":"cancel","reversesTradeId":"example-buy"}`; אפשר להוסיף אחריו עסקה חלופית. לא מוחקים עסקאות או משכתבים את היסטוריית Git. האתר מציג היסטוריית קניות ומכירות, כולל עסקאות ממתינות ומבוטלות; הסכומים לפני עמלה ועמלות מוצגים בנפרד. סכום מתוכנן מסומן בעסקה ממתינה, וסכום שלא ניתן לחישוב אינו מוצג. היומן ציבורי כאשר האתר או המאגר ציבוריים.

## מקורות אוטומטיים אופציונליים

### TASE through TASEKit

The seven funds are configured with `provider: "tase"`. The adapter uses [TASEKit](https://github.com/guyru/tasekit) (MIT license, pinned to the reviewed commit) and needs no API key. Python 3.11 or later is required.

```powershell
python -m pip install -r requirements-tase.txt
python scripts\update.py --fetch-tase
```

Mutual funds are read from MAYA's fund history (redemption price), from 14 days before the tracking start through today. ETFs and stocks (`type: "etf"` or `"stock"`, with the TASE security number as `id`) use the exchange's end-of-day history through yesterday. All prices are stored as dated observations in agorot. Later runs ask only for the last few stored days onward. Failures keep the existing history, and a different price for an already stored date is reported instead of overwritten. Fees and NAV details are not stored.

The script prints the latest price for each security. Compare it with the MAYA page and verify each security's quote unit: only fund 5102876 has been checked to be quoted in agorot. Purchase prices are locked into `config/trades.json` on the first successful run.

TASEKit is unofficial. [MAYA's robots policy](https://maya.tase.co.il/robots.txt) closes `/api/` to automated clients, and [TASE's terms](https://www.tase.co.il/he/content/about/terms_of_service/) require written approval to publish the data. The scheduled and manually dispatched GitHub workflow fetches TASE prices and commits and publishes the results; enable and use it only with the necessary authorization for automated access, storage and publication. A private repository does not by itself grant those rights.

### EODHD

EODHD found none of the seven funds, so no security currently uses it; `--fetch-eodhd` applies only to securities configured with `provider: "eodhd"`. To search the seven IDs, in the PowerShell terminal where you set `API_EODHD_KEY`:

```powershell
python scripts\update.py --search-eodhd
```

This makes one search request per security and prints identifiers without storing prices. A search result is not proof of a match: check the exact fund identity, type, exchange and ISIN. An empty result means that this search did not find a match, not necessarily that the fund is unavailable under another identifier.

To search by ISIN or name instead, supply one or more queries:

```powershell
python scripts\update.py --search-eodhd --eodhd-query IL0051028764 --eodhd-query "Harel Infrastructure"
```

Each query uses an API call. Search matches must still be verified against the actual fund before configuring a ticker.

For each verified fund, edit its entry in `config/securities.json`: set `ticker` to the verified EODHD `Code.Exchange` symbol, and `quoteUnit` to the verified price unit (`"ILS"` for shekels, or `"agorot"` for agorot). Do not use the example as a real ticker:

```json
{ "ticker": "EXAMPLE.EXCHANGE", "provider": "eodhd", "quoteUnit": "ILS" }
```

Once configured, run:

```powershell
python scripts\update.py --fetch-eodhd
```

The updater requests daily **unadjusted closes**, from 14 calendar days before each tracking start through yesterday, to include a prior trading day's price when needed. It saves provider-dated observations, retains existing history on failure and reports missing mappings, empty responses or conflicting observations. Today's price is excluded to avoid accepting an unfinished session. Existing trade prices are not silently changed. Historical coverage and actual fund availability depend on EODHD and the subscription; no API call is made for an unconfigured ticker.

The key is read from `API_EODHD_KEY`, never from a repository file. EODHD requires the key in the request URL, so avoid sharing request URLs or logs that contain it. The [free plan](https://eodhd.com/financial-apis/api-for-historical-data-and-volumes) is described as personal use; verify storage and public-display rights before fetching or publishing.

The GitHub workflow does not fetch EODHD by default. Once all required symbols and units are verified and the license permits publication, add a GitHub Actions secret named `API_EODHD_KEY` and a variable `ENABLE_EODHD` set to `true`. Scheduled and manually dispatched runs then fetch prices; push-triggered runs do not. Keep the key out of Git and do not use a public repository to store data without publication rights.

### API Ninjas

אפשר להגדיר קרן ב־`config/securities.json` עם `provider: "api_ninjas"` וסימול בפורמט `IL:מספר-קרן`, או מניה (`type: "stock"`) עם סימול הספק, מטבע ו־`quoteUnit` מתאים; יש לאמת את כיסוי הנייר ואת יחידות המחיר. המתאם משתמש במשתנה הסביבה `API_NINJAS_KEY` ואינו שומר את המפתח בקבצים.

באותו חלון PowerShell שבו מריצים את הסקריפט:

```powershell
$env:API_NINJAS_KEY = 'YOUR_API_KEY'
python scripts\update.py --fetch-api-ninjas --api-ninjas-date 5102876=YYYY-MM-DD
```

יש להחליף את ערך המפתח ואת התאריך בדוגמאות. ניתן לציין `--api-ninjas-date` כמה פעמים, פעם אחת לכל נייר שרוצים לעדכן. **התאריך חייב להיות תאריך שער הסגירה או ה־NAV האמיתי של המחיר הנוכחי שהספק מחזיר**, לאחר אימות ידני, ולא תאריך ההרצה או תאריך הקנייה לפי הנחה. המתאם אינו מאמת את נכונות התאריך מול הספק; אין להזין תאריך אם אינו ידוע. יש לוודא גם שהמחיר הוא שער סופי ולא ציטוט תוך־יומי. קרן שלא צוין לה תאריך לא תתעדכן.

ממשק הקרנות מספק את המחיר העדכני בלבד ואינו מתעד תאריך NAV או מחירים היסטוריים יומיים בתיעוד שלו. לכן הוא אינו משלים את מחירי הרכישה הישנים, והעדכון אינו מתוזמן אוטומטית: מחירים אלה ותאריכיהם דורשים מקור נפרד. מחיר הקרן דורש מנוי בתשלום; במנוי חינמי תוחזר שגיאה במקום מחיר. בהתאם לתנאי [API Ninjas](https://api-ninjas.com/pricing), יש לוודא שהמנוי מאפשר גם אחסון ופרסום לפני הרצת המתאם או פריסה ציבורית. `API_NINJAS_KEY` נשאר רק בחלון הטרמינל ואין להוסיף אותו ל־Git.

### Yahoo

קיים מתאם Yahoo אופציונלי למניות או ETF שסמלן אומת, ולא לקרנות הראשוניות. לאחר בדיקת רישיון האחזור והפרסום, ניתן להגדיר בנייר `provider: "yahoo"`, `ticker`, `quoteUnit` (שם המטבע או `agorot`) ו־`market: "TA"` לנייר ישראלי. למטבע זר ניתן להגדיר ב־`config/fx.json` למשל `{"from":"USD","ticker":"ILS=X","provider":"yahoo"}`; יש לאמת שכיוון השער הוא שקל ליחידת המטבע. רק לאחר מכן מתקינים `python -m pip install -r requirements.txt` ומריצים `python scripts\update.py --fetch-yahoo`. שערי FX אוטומטיים נלקחים עד יום קודם כדי להימנע מציטוט תוך־יומי.

במאגר GitHub ניתן להגדיר משתנה Actions בשם `ENABLE_YAHOO` עם הערך `true` רק לאחר בדיקת תנאי השימוש, כולל זכויות פרסום באתר ציבורי. Yahoo אינה מבטיחה כיסוי או זמינות, ו־[yfinance](https://ranaroussi.github.io/yfinance/index.html) מציין שממשק Yahoo מיועד לשימוש אישי. במקרה כשל נשמרים ערכים קודמים, מוצגת אזהרה והריצה מסומנת ככושלת.

## GitHub Pages

ה־workflow המוכן פועל בכל push ל־main, ידנית, וב־19:07 UTC מדי יום (21:07 או 22:07 בישראל לפי שעון חורף/קיץ). בעדכון מתוזמן או ידני הוא מתקין TASEKit ומאחזר מחירים; בהרצת push הוא בונה ללא אחזור. יש להגדיר Pages עם מקור GitHub Actions ולהפעיל הודעות כשל בהגדרות החשבון. הוא שומר נתונים שהשתנו ב־Git ומפרסם את האתר באותה ריצה; אם ה־push נכשל בגלל שינוי מקביל הוא לא פורס את הנתונים הישנים. GitHub אינו מבטיח דיוק בתזמון או זמינות רציפה.

האתר, הנתונים, יומן העסקאות והיסטוריית Git גלויים לציבור במאגר ציבורי. אין להוסיף פרטים אישיים או את קובצי ההתכתבות למאגר.
