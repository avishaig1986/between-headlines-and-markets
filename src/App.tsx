import { useEffect, useMemo, useState } from 'react';
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';

interface Security {
  id: string;
  name: string;
  type: string;
  currency: string;
  trackingStart: string;
  funderUrl: string | null;
}

interface Price {
  securityId: string;
  date: string;
  price: string;
  currency: string;
  source: string;
}

interface Position {
  securityId: string;
  entryDate: string;
  units: string;
  costBasisIls: string;
  entryPriceIls: string;
  currentPrice: Price | null;
  valueIls: string | null;
  returnPercent: string | null;
  weightPercent: string | null;
}

interface PendingTrade {
  id: string;
  securityId: string;
  date: string;
  amountIls: string | null;
  reason: string;
}

interface Transaction {
  id: string;
  securityId: string;
  date: string;
  action: 'buy' | 'sell';
  amountIls: string | null;
  feeIls: string;
  status: 'completed' | 'pending' | 'cancelled' | 'scheduled' | 'rejected';
  cancelledAt: string | null;
  pendingReason: string | null;
  rejectionReason: 'insufficient_cash' | 'insufficient_units' | null;
}

interface Point {
  date: string;
  returnPercent: string | null;
  price?: string;
  priceDate?: string;
  currency?: string;
  source?: string;
  fxDate?: string | null;
}

interface HistoryPoint extends Point {
  cashIls: string | null;
  totalValueIls: string | null;
}

interface Dashboard {
  portfolio: { initialCashIls: string; trackingStart: string };
  securities: Security[];
  positions: Position[];
  pendingTrades: PendingTrade[];
  transactionHistory: Transaction[];
  observations: { prices: Price[] };
  history: HistoryPoint[];
  securitySeries: Record<string, Point[]>;
  updatedAt: string;
  asOfDate: string;
  fetchFailures: string[];
}

const money = (value: string | number | null | undefined) =>
  value == null ? '—' : new Intl.NumberFormat('he-IL', {
    style: 'currency', currency: 'ILS', maximumFractionDigits: 2,
  }).format(Number(value));

const percent = (value: string | number | null | undefined) => {
  if (value == null) return '—';
  const number = Number(value);
  return `${number > 0 ? '+' : ''}${number.toFixed(2)}%`;
};

const dateLabel = (value: string | undefined) => value
  ? new Intl.DateTimeFormat('he-IL', { day: '2-digit', month: '2-digit', year: 'numeric', timeZone: 'UTC' }).format(new Date(`${value}T12:00:00Z`))
  : '—';

function Metric({ label, value, detail }: { label: string; value: string; detail: string }) {
  return (
    <article className="metric">
      <span className="metric-label">{label}</span>
      <strong dir="ltr">{value}</strong>
      <span className="metric-detail">{detail}</span>
    </article>
  );
}

function App() {
  const [data, setData] = useState<Dashboard | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState('portfolio');

  useEffect(() => {
    const controller = new AbortController();
    fetch(`${import.meta.env.BASE_URL}dashboard.json`, { signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        return response.json() as Promise<Dashboard>;
      })
      .then(setData)
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : String(reason));
      });
    return () => controller.abort();
  }, []);

  const security = data?.securities.find((item) => item.id === selected);
  const rawPoints = data ? (selected === 'portfolio' ? data.history : data.securitySeries[selected] ?? []) : [];
  const chartPoints = useMemo(() => rawPoints.map((point) => ({
    ...point,
    value: point.returnPercent === null ? null : Number(point.returnPercent),
  })), [rawPoints]);
  const validPoints = chartPoints.filter((point) => point.value !== null);
  const latest = data?.history.at(-1);
  const updatedLabel = data ? new Intl.DateTimeFormat('he-IL', {
    dateStyle: 'short', timeStyle: 'short', timeZone: 'Asia/Jerusalem',
  }).format(new Date(data.updatedAt)) : null;

  if (error) {
    return <main className="state"><h1>לא ניתן לטעון את נתוני התיק</h1><p dir="ltr">{error}</p><p>יש להריץ את סקריפט העדכון ולרענן את הדף.</p></main>;
  }
  if (!data) return <main className="state"><p>טוענים את התיק...</p></main>;

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark" aria-hidden="true">↗</div>
          <div><strong>בין הכותרות לשווקים</strong><span>BETWEEN HEADLINES & MARKETS</span></div>
        </div>
        <div className="topbar-status"><span className="status-dot" /> תיק מעקב וירטואלי</div>
      </header>

      <main className="content">
        <div className="intro">
          <div>
            <div className="eyebrow"><span /> מבט על התיק</div>
            <h1>הרעיונות שלנו, <span>במספרים.</span></h1>
            <p>עוקבים יחד אחרי הרעיונות שעלו בקבוצה, מהכותרת ועד לשוק.</p>
          </div>
          <div className="updated">עודכן לאחרונה<br /><strong dir="ltr">{updatedLabel}</strong></div>
        </div>

        {(data.pendingTrades.length > 0 || data.fetchFailures.length > 0) && (
          <div className="notice" role="status">
            <span className="notice-icon" aria-hidden="true">!</span>
            <div><strong>חסרים נתונים לחישוב התיק</strong><p>
              {data.pendingTrades.length > 0 && `${data.pendingTrades.length} רכישות ממתינות למחיר או להשלמת רכישה קודמת. `}
              {data.fetchFailures.length > 0 && 'עדכון מחירי השוק נכשל; ייתכן שהנתונים ישנים. '}
              עד להשלמת הנתונים לא נציג שווי או תשואה משוערים.
            </p></div>
          </div>
        )}

        <section className="metrics" aria-label="סיכום התיק">
          <Metric label="שווי התיק" value={money(latest?.totalValueIls)} detail="כולל יתרת מזומן" />
          <Metric label="תשואה מצטברת" value={percent(latest?.returnPercent)} detail="מאז תחילת מעקב התיק" />
          <Metric label="יתרת מזומן" value={money(latest?.cashIls)} detail="לאחר עסקאות תקינות" />
          <Metric label="סכום התחלתי" value={money(data.portfolio.initialCashIls)} detail={`תחילת מעקב · ${dateLabel(data.portfolio.trackingStart)}`} />
        </section>

        <section className="card chart-card">
          <div className="section-head chart-head">
            <div><span className="section-kicker">PERFORMANCE</span><h2>איך הביצועים נראים?</h2>
              <p>{selected === 'portfolio' ? 'התשואה המצטברת של התיק מאז תחילת המעקב' : 'שינוי במחיר הנייר בשקלים, ביחס לנקודת הבסיס הראשונה'}</p>
            </div>
            <label className="select-label">בחירת תצוגה
              <select value={selected} onChange={(event) => setSelected(event.target.value)}>
                <option value="portfolio">כל התיק</option>
                {data.securities.map((item) => <option key={item.id} value={item.id}>{item.name} · {item.id}</option>)}
              </select>
            </label>
          </div>
          <div className="chart-meta">
            <span>תחילת מעקב: {dateLabel(security?.trackingStart ?? data.portfolio.trackingStart)}</span>
            <span>תחילת נתונים זמינים: {dateLabel(validPoints[0]?.date)}</span>
          </div>
          {validPoints.length ? (
            <div className="chart" dir="ltr" role="img" aria-label={`גרף ביצועים: ${security?.name ?? 'כל התיק'}`}>
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={chartPoints} margin={{ top: 16, right: 20, bottom: 8, left: 0 }}>
                  <CartesianGrid stroke="#e9eeeb" vertical={false} />
                  <XAxis dataKey="date" tickFormatter={(value: string) => value.slice(5)} tickLine={false} axisLine={false} minTickGap={32} />
                  <YAxis tickFormatter={(value: number) => `${value.toFixed(1)}%`} tickLine={false} axisLine={false} width={60} />
                  <Tooltip content={({ active, payload, label }) => {
                    if (!active || !payload?.length) return null;
                    const point = payload[0]?.payload as (Point & { value: number | null }) | undefined;
                    if (!point) return null;
                    return <div className="chart-tooltip"><strong>{dateLabel(String(label))}</strong>
                      <span>ביצועים: <b dir="ltr">{percent(point.value)}</b></span>
                      {point.price && <span>מחיר: <b dir="ltr">{point.price} {point.currency}</b></span>}
                      {point.priceDate && <span>מחיר נכון ל־{dateLabel(point.priceDate)}</span>}
                      {point.source && <span>מקור: {point.source}</span>}
                      {point.fxDate && <span>שער המרה נכון ל־{dateLabel(point.fxDate)}</span>}
                    </div>;
                  }} />
                  <Line type="linear" dataKey="value" stroke="#14836b" strokeWidth={3} dot={validPoints.length === 1} connectNulls={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="chart-empty">
              <div className="empty-icon" aria-hidden="true">⌁</div>
              <strong>הגרף ממתין לנתונים</strong>
              <p>כשיהיו מחירים תקינים מתחילת המעקב, הביצועים יוצגו כאן.</p>
            </div>
          )}
          {security && <p className="chart-footnote">שינוי מחיר הנייר אינו בהכרח זהה לתשואת ההחזקה האישית, למשל לאחר כמה רכישות.</p>}
        </section>

        <section className="card holdings-card">
          <div className="section-head">
            <div><span className="section-kicker">WATCHLIST</span><h2>ניירות במעקב</h2><p>הניירות שעלו בקבוצה וההקצאה הווירטואלית המתוכננת.</p></div>
            <span className="count-pill">{data.securities.length} ניירות</span>
          </div>
          <div className="table-wrap">
            <table>
              <thead><tr><th>נייר ערך</th><th>תחילת מעקב</th><th>מועד כניסה</th><th>מחיר כניסה ממוצע</th><th>מחיר עדכני</th><th>שווי / הקצאה</th><th>משקל</th><th>תשואה</th><th>קישור</th></tr></thead>
              <tbody>
                {data.securities.map((item) => {
                  const position = data.positions.find((value) => value.securityId === item.id);
                  const pending = data.pendingTrades.find((value) => value.securityId === item.id);
                  const currentPrice = data.observations.prices.filter((value) => value.securityId === item.id).at(-1);
                  const oldPrice = currentPrice && (Date.parse(`${data.asOfDate}T00:00:00Z`) - Date.parse(`${currentPrice.date}T00:00:00Z`)) / 86400000 > 7;
                  return (
                    <tr key={item.id}>
                      <td><button className="security-name" onClick={() => setSelected(item.id)}>{item.name}</button><span className="security-id" dir="ltr">{item.id}</span></td>
                      <td>{dateLabel(item.trackingStart)}</td>
                      <td>{dateLabel(position?.entryDate)}</td>
                      <td>{money(position?.entryPriceIls)}</td>
                      <td>{currentPrice ? <><span dir="ltr">{currentPrice.price} {currentPrice.currency}</span><small>נכון ל־{dateLabel(currentPrice.date)} · {currentPrice.source}{oldPrice && ' · נתון ישן'}</small></> : '—'}</td>
                      <td>{position?.valueIls ? money(position.valueIls) : pending?.amountIls ? <>{money(pending.amountIls)}<small>הקצאה ממתינה</small></> : '—'}</td>
                      <td>{position?.weightPercent == null ? '—' : `${Number(position.weightPercent).toFixed(2)}%`}</td>
                      <td><span className={Number(position?.returnPercent) < 0 ? 'negative' : 'positive'}>{percent(position?.returnPercent)}</span></td>
                      <td>{item.funderUrl ? <a href={item.funderUrl} target="_blank" rel="noopener noreferrer">Funder ↗</a> : <span className="muted">לא זמין</span>}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
        <section className="card">
          <div className="section-head">
            <div><span className="section-kicker">TRANSACTIONS</span><h2>היסטוריית עסקאות</h2><p>קניות ומכירות בסכומים לפני עמלה, כולל עסקאות מתוכננות, ממתינות, שנדחו או בוטלו.</p></div>
            <span className="count-pill">{data.transactionHistory.length} עסקאות</span>
          </div>
          {data.transactionHistory.length ? <div className="table-wrap">
            <table className="transactions-table">
              <thead><tr><th>תאריך</th><th>נייר ערך</th><th>פעולה</th><th>סכום לפני עמלה</th><th>עמלה</th><th>סטטוס</th></tr></thead>
              <tbody>{data.transactionHistory.map((transaction) => {
                const item = data.securities.find((value) => value.id === transaction.securityId);
                return <tr key={transaction.id}>
                  <td>{dateLabel(transaction.date)}</td>
                  <td>{item?.name ?? transaction.securityId}<span className="security-id" dir="ltr">{transaction.securityId}</span></td>
                  <td>{transaction.action === 'buy' ? 'קנייה' : 'מכירה'}</td>
                  <td>{money(transaction.amountIls)}{['pending', 'scheduled', 'rejected'].includes(transaction.status) && transaction.amountIls && <small>סכום מתוכנן</small>}</td>
                  <td>{money(transaction.feeIls)}</td>
                  <td>{transaction.status === 'completed' ? 'בוצעה'
                    : transaction.status === 'pending' ? 'ממתינה לנתונים'
                    : transaction.status === 'scheduled' ? 'מתוכננת'
                    : transaction.status === 'rejected' ? <>נדחתה<small>{transaction.rejectionReason === 'insufficient_cash' ? 'אין די מזומן' : 'אין די יחידות'}</small></>
                    : <>בוטלה<small>בתאריך {dateLabel(transaction.cancelledAt ?? undefined)}</small></>}</td>
                </tr>;
              })}</tbody>
            </table>
          </div> : <p className="muted">אין עסקאות להצגה.</p>}
        </section>
        <footer><strong>הערה חשובה</strong><p>תיק מעקב וירטואלי למידע בלבד; אין באמור ייעוץ השקעות. התשואה אינה כוללת דיבידנדים ואינה מתואמת לפיצולים. מחירי העבר והנתונים עשויים להיות חסרים או מעוכבים.</p></footer>
      </main>
    </div>
  );
}

export default App;
