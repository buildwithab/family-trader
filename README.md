# Family Trader – signal system (Phase 1)

Every weekday at ~7 pm IST this system downloads NSE prices, runs three strategies and sends each
family member a Telegram + email message saying exactly what to place in Kite. **It never places
orders itself** – everyone approves and places their own orders in their own Zerodha account.

| Part | What it does | How often you act |
|---|---|---|
| Momentum | Holds the strongest 5/10/20 stocks (by account size); keeps a stock while it stays in the top 2× | Once a month, the first trading day on/after the 16th, ~5–10 min |
| Breakout (VCP) | Minervini-style tight-base breakouts; buy GTT at the trigger, stop GTT 5–8% below | 1–2 evenings a week, ~1 min each |
| Nifty/Gold | Holds whichever of a Nifty 50 ETF or GOLDBEES is stronger (else LIQUIDBEES) | ~2 switches a year |
| Crash rule | Nifty month-end below its 10-month average → half the momentum money moves to Nifty/Gold | ~1–2 times a year |

Profiles (Momentum / VCP / Nifty-Gold): **aggressive 50/30/20** (under ₹5L: **60/0/40**), **conservative 20/40/40**.
Every message also carries 1–2 market headlines; on quiet days, a short process reminder.
Backtest 2007–2026 (after tax, costs, survivorship-free data): aggressive ~16%/yr, worst fall −38%;
conservative ~13%/yr, worst fall −23%. History, not a promise.

## One-time setup (about 30 minutes)

1. **GitHub** – create a free account, then create a **private** repository named `family-trader`
   and upload this folder (or connect GitHub in claude.ai settings and let Claude push it).
2. **Telegram bot** – in Telegram open **@BotFather** → `/newbot` → choose a name and a username
   ending in `bot`. Copy the token it gives you. **Never paste the token into a chat** – it goes only
   into GitHub Secrets (step 4).
3. **Email** – a Gmail account for the system → turn on 2-Step Verification → Google Account →
   Security → *App passwords* → create one called "family-trader". Copy the 16-character password.
4. **GitHub Secrets** – repo → Settings → Secrets and variables → Actions → *New repository secret*:
   - `TELEGRAM_BOT_TOKEN` – from step 2
   - `SMTP_USER` – the Gmail address
   - `SMTP_PASS` – the app password
   - `ADMIN_CHAT_ID` – your Telegram chat ID (step 5)
5. **Chat IDs** – each person opens the bot in Telegram and presses **Start**. Then repo → Actions →
   run the *whoami* step (or locally: `TELEGRAM_BOT_TOKEN=... python -m tsys.whoami`) and put each
   number into `config/members.yaml` as `telegram_chat_id`, plus their `email`.
6. **Your settings** in `config/members.yaml`: real `start_capital_rs`, `avoid_symbols` (anything your
   smallcase already holds), and `instruments` if your smallcase holds `SETFNIF50`.
7. **Test run** – repo → Actions → *daily-signals* → *Run workflow*. You should get a message
   marked **PAPER RUN**.

Run in `mode: paper` for 4–6 weeks. Compare the messages with what you'd expect; then switch to
`mode: live`.

## Daily routine (phone)

- **~7–7:30 pm**: message arrives. If it says "Nothing to do", you're done.
- **Buy GTTs** (VCP): Kite → stock → *Create GTT* → Single → Buy, trigger + limit from the message.
  They're valid for the next day only; the next evening's message tells you to delete untriggered ones.
- **Stop GTTs**: after a VCP buy fills, the message says *SET stop* → Kite → *Create GTT* → Single → Sell.
- **Month start orders**: 9:15–9:30 am, limit orders, product CNC. Sells first, then buys.
- If a message says **DATA PROBLEM** or the watchdog says the run is missing: do nothing that day.

## Adding money / people

- **Money**: add a dated entry under the member (Claude will add a `deposit` command in Phase 2);
  for now tell Claude and it updates `state/<member>.json`. New money is split by the profile.
- **People**: copy a member block in `config/members.yaml`, choose `aggressive` or `conservative`.

## Safety nets

- Health check: stale or incomplete data → no signals, explicit warning.
- Failure alert: if the evening run crashes, the admin gets a Telegram alert.
- Morning watchdog (7:45 am): alerts if last night's run is missing.
- Messages go to Telegram **and** email; one failing doesn't stop the other.

## Known limits (Phase 1)

- No broker connection: fills are inferred from prices. Reply/tell Claude when you skip or change
  an order; a monthly upload of your Kite holdings (Phase 2) will reconcile automatically.
- Prices come from Yahoo Finance (free). Rare bad ticks are possible; the health check catches
  gross failures, not every error.
- Uninvested VCP cash sits idle; parking it in LIQUIDBEES is a Phase 2 improvement.
- Exchange holidays: a month-end that falls on a holiday is processed on the next run.

## Research

Dec 2026 stress test (`research/timing.py`, `regime.py`, `variants.py`, `options_test.py`):
- Rebalance day: 10 days of the month × rolling 10-year windows 2007–2026 → mid-month (16th–25th) beat the 1st in both
  periods; the 16th was chosen. Every-2-weeks trading did not help (same return, slightly deeper falls).
- Crash signals (trend, 200-day, breadth, VIX) flag a ≥10% fall in the next 3 months only ~25–30% of the time
  (vs 17% base rate). The trend rule is kept as insurance against long bear markets, not as a forecast.
- Option selling (Nifty put spreads, covered calls, 2016–2026): ~4–5%/yr after tax at sane sizes → rejected.
- 25+ mixes compared; small accounts: 10 stocks beat 5 (higher return, shallower falls).

`research/` holds the backtest code (survivorship-free NSE data 2015–2026, Yahoo 2007–2015).
`research/test_matches_backtest.py` proves the live code picks exactly what the backtest picked
(112/112 month-ends for momentum, 112/112 dates and 1,102 setups for VCP).
