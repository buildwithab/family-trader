# Family Trader – complete playbook (stocks)

Read this before working on the stock system in a new chat. The mutual-fund work is separate: see `claude/mutual-funds-plan.md`.

## 1. What it is (one paragraph)
A semi-automated, long-term, rules-based NSE stock system for family Zerodha Kite accounts. Every weekday at 19:00 IST a GitHub Action downloads end-of-day prices from Yahoo, runs three strategies, and sends each account a message on Telegram and by email. On WhatsApp there's an optional heads-up. The message says exactly what to do tomorrow at 9:15, or that nothing needs doing.
- **A human places every order.** Zerodha requires manual placement for retail users, and we never automate logins or passwords.
- A Cloudflare Worker ("hub") adds:
  - ✅/❌ buttons on the message
  - a one-tap Kite basket page for each day's orders
  - `/add` and `/withdraw` for money moving in or out
  - a Kite holdings-file check
  - a phone dashboard
- It runs on free tiers only, with no paid API.

## 2. Owner, accounts, rules
- Aswin (AB) runs the backend. Each account holder uses their **own money in their own Kite account**.
- **Aparna:** aggressive profile, ₹1L, **paper mode** since 8 Dec 2026, going live after 4–6 weeks.
  - She has 22 old holdings. Policy `sell_weak`: weak ones get real SELL orders now, and again at each month-end review.
- **Dad:** aggressive profile, ₹1L, paper. Inactive until his Telegram chat ID is added (he sends `/id` to the bot).
- Later: Aparna's brother, Aswin's sister (copy a member block).
- **Standing rules:**
  - No new strategies, intraday trading or option selling.
  - Any new idea gets a backtest first, then a paper run, and only then a decision.
  - "One rule for everyone": all accounts use the aggressive profile unless someone chooses balanced.

## 3. Strategies (final, after testing)
| Part | Rule |
|---|---|
| **Momentum** | Rank liquid NSE stocks (turnover ≥ ₹3 Cr, price ≥ ₹30) by RS = 0.4·3m + 0.2·6m + 0.2·9m + 0.2·12m. Hold the top N; keep a holding while it stays in the top 2N. Trade on the first trading day on/after the **16th**. N by momentum-part size: under ₹50k → 5, ₹50k–₹2L → 10, ₹2L+ → 20. |
| **Breakout (Minervini trend template + VCP)** | Only when Nifty is above its 200-day average and the part is at least ₹1L. Buy-stop (GTT) at the 10-day high. Stop 5–8% below entry, 1.25% risk per trade, max 20% per position, 8 positions. Move the stop to breakeven at +3R. Exit on a close below the 50-day average. |
| **Nifty/Gold** | At month-end score = 0.5·6m + 0.5·12m return. Hold SETFNIF50 or GOLDBEES, whichever leads by more than 3%. If neither is positive, hold LIQUIDBEES. |
| **Crash rule** | Nifty's month-end close below its 10-month average → half of the momentum money moves to Nifty/Gold until it's back above. |

**Mixes:**
- Aggressive: 50/30/20 (momentum / breakout / Nifty-Gold). Below ₹5L total it's 60/0/40, because breakout needs size.
- Balanced: 40/30/30. Below ₹5L it's 50/0/50.

**Backtest results (after all costs and tax, survivorship-free NSE data 2015–2026):**

| Mix | Return per year | Worst fall | Notes |
|---|---|---|---|
| 50/30/20 | 17.0% | −37% | 2008-style crash: −32% |
| 40/30/30 | 16.0% | −33% | 2008: −25% |
| 60/40 (small account) | — | −48% | 2008 and 2022; falls of 15%+ happened 9 times in 18 years, all recovered in 3–30 months |

The end-to-end replay of the live code, 2016-06 to 2026-09, gave **+23.0%/yr with a worst fall of −34.9%**, vs Nifty +10.3%/yr. That matches the research (+22.5% / +25.0%).

## 4. What we researched and rejected (and why)
- **YouTube algo videos and books:**
  - Stock Market Wizard (Minervini) → kept as the breakout part.
  - Intelligent Investor (Graham) → tested, weaker than momentum on NSE, so dropped.
- **Day/swing trading and full automation:** rejected. Costs, regulation (retail orders must be placed by hand), and backtests didn't hold up.
- **Monthly income goal:** dropped. The goal is growing the money.
- **Rebalance day:** tested days 1/4/7/…/28 over 10-year windows starting 2007–2020. **Mid-month (the 16th) beat the 1st.** Checking every 2 weeks added nothing.
- **Crash prediction and regime switching:** signals were right only 25–30% of the time (17% base rate). Only the simple 10-month-average crash rule was kept.
- **Option selling:** ~4–5%/yr after tax. Rejected.
- **Stock count:** 10 stocks beat 5. Hence the size steps.
- **Lump sum vs staggered over 3/6/12 months:** no real difference. Lump sum came out ahead in 57–59% of start dates, with the same median after 3 years. Spreading a big lump over 3 parts is optional, for peace of mind.
- **Adding money:**
  - ₹1L start + ₹1L every 3 months (₹40L put in) → after 10 years: worst ₹69L, typical ₹1.08Cr, best ₹1.61Cr.
  - Every 2 months (₹60L put in) → ₹1.02Cr / ₹1.62Cr / ₹2.39Cr.

### Dec 2026 loss-reduction research (momentum part)
Test bench `research/momvariants.py` and `research/paths.py`: 23+ variants on 2016–2026 (no survivorship bias) and 2004–2016 (includes 2008), each on 10 rebalance days.
- **Adopted: skip stocks with 1-year volatility above 60%** (`momentum.max_volatility: 0.60`), switched on in paper from 18 Dec 2026.
  - Momentum alone: smaller worst fall on 20 of 20 paths; equal or better return on 80–100% of them.
  - Full system replay 2016–26: +24.0%/yr and −29% worst fall, vs +21.5% and −35% without it.
  - ₹1L 60/40 account: better return in 3 of 4 start dates, smaller worst fall in 3 of 4.
- **Rejected:**
  - Excluding ASM-style surveillance stocks: return 33% → 16%, because it removes the big winners.
  - Fixed stops (15/25%) and trailing stops (20/30%).
  - A market-breadth filter.
  - The FIP smoothness filter and skipping the last month: worse or no help.
- **Not adopted (trade-off):**
  - 52-week-high filter: smaller falls but lower return, and a bad 2025–26.
  - Volatility targeting: smaller falls; return gain only in 2004–16. It overlaps the crash rule.
- **2026 replay** (₹1L + ₹9k/month, Jan–Nov): +2.0% vs Nifty −2.4%, worst fall −22%. Raymond never made the top 10 on a buying day (ranks 33, 19, 12 on 16 Sep/Oct/Nov). The live system bought it only on day one (8 Dec) near its top, and sold it −22% on the 16 Dec swap.
- **Data note:** the offline panel's open/high/low are already split-adjusted and only "close" is raw. Never multiply opens by adj/close.

## 5. Architecture
- **Repo:** `github.com/buildwithab/family-trader` (private). Work directory in Claude sessions: `/home/claude/family-trader`.
  - Push with `git -c push.negotiate=true push`.
  - Commits end with the Co-Authored-By / Claude-Session lines.
- **Config:**
  - `config/strategy.yaml`: strategy parameters.
  - `config/members.yaml`: accounts, profiles, deposits, chat IDs, emails, `legacy_holdings`, `legacy_policy`, `kite_api_key`, `mode: paper|live`, `active`.
  - `config/universe.csv`: fallback list of stock symbols.
  - `config/hub_url.txt`: the hub's address.
- **Code (`tsys/`):**
  - `data.py`: Yahoo and offline panel prices, plus the data-health check (≥60% coverage, ≥500 stocks).
  - `strategies.py`: indicators and the signal rules.
  - `portfolio.py`: the books (sleeves, cash, NAV units, flows).
  - `run.py`: the nightly loop.
  - `notify.py`: message layout, Telegram, email, WhatsApp nudge.
  - `news.py`: headlines and quiet-day tips.
  - `hub.py`: link to the Cloudflare hub.
  - `extras.py`: old holdings, Kite holdings check, report card, tax flags, rough-patch note, split/bonus handling.
- **State:** `state/<member>.json`, committed by the bot every night. **Logs:** `logs/last_run.txt`.
- **Workflows:**
  - `daily.yml`: 19:00 IST on weekdays, plus manual runs and pushes to `trigger/run-now.txt`. A scheduled run stands down if a manual run already handled the day. It pulls and rebases before pushing state.
  - `watchdog.yml`: 07:45 IST, alerts if last night's run is missing.
  - `deploy-hub.yml`: deploys `cloudflare/` with wrangler, creates the KV store, sets the Worker's secrets (derived from the bot token) and the Telegram webhook.
  - `whoami.yml`
- **Hub:** `https://family-trader-hub.aswinworkmail01.workers.dev` (Worker `family-trader-hub`, KV `family-trader-hub`).
  - Routes: `/tg` (webhook), `/api/push`, `/api/inbox`, `/b/<id>/<date>?k=` (basket), `/kite/done`, `/?k=` (dashboard).
- **GitHub secrets:**
  - `TELEGRAM_BOT_TOKEN`, `SMTP_USER` (stockman.alert@gmail.com), `SMTP_PASS` (Gmail app password)
  - `CLOUDFLARE_API_TOKEN` (Workers template, **no IP filter**), `CLOUDFLARE_ACCOUNT_ID`
  - optional `CALLMEBOT_KEY` and `WHATSAPP_PHONE`
  - **Never paste secrets into chat.**
- **Kite developer app:** API key `i42ivccmeo5elblq`, redirect URL set to the hub's `/kite/done`. Used only for the Publisher basket: an HTML form posted to `kite.zerodha.com/connect/basket` from the user's browser. No API session, no static IP, and GTTs aren't supported there.

## 6. Daily, monthly, money flows (how to operate)
- **Message order:**
  1. Paper banner
  2. Value and NAV
  3. 🧹 old-holdings sells (real even in paper)
  4. Tomorrow's 9:15 orders
  5. GTTs to set by hand
  6. Stop changes
  7. Notes
  8. Month-end line, report card and old-holdings review
  9. 📰 headlines
  10. 💡 tip on quiet days
  11. Buttons
- **Adding money:**
  1. Move the money into Kite first.
  2. Send `/add 40000` to the bot (or `/add 1000000 3` to spread it over 3 months).
  3. That evening's message has the orders.
  - Additions under 5% of the account wait for the next rebalance.
  - `/withdraw 20000` creates sell orders.
  - Same amount + same day + same account counts once.
  - Or edit `deposits: [{date, amount, spread_months}]` in members.yaml.
- **Monthly:** Kite → Holdings → Download, then send the file to the bot. The run fixes the books. In live mode, the system's positions are counted first and anything extra becomes an old holding.
- **Month-end:** report card vs Nifty (month / year / since start), best and weakest stocks, old-holdings review.
- **Tax:**
  - ⏳ flag when a sell comes 300–365 days after buying: shows the saving from waiting for long-term (20% → 12.5%) and the break-even fall. The system still sells by default.
  - March: an optional ping about the ₹1.25L tax-free long-term gains.
- **Rough patch:** a message at −15/−20/−25…% from the peak, with backtest history. Its point is to keep everyone following the rules.

## 7. Go-live checklist (Aparna)
- [x] Kite redirect URL
- [ ] DDPI (₹100 + GST), so sells don't need TPIN every time
- [ ] One small real basket through 📲 to confirm Publisher works on the Personal app
- [ ] `mode: live` in members.yaml
- [ ] CA check if anyone ever adds money into another person's account (gift/clubbing rules). Today each person uses their own money.

## 8. Bugs found and fixed (keep these in mind)
1. Unadjusted splits and bonuses in the NSE bhavcopy research data → fixed with Yahoo returns plus a heuristic.
2. Date unit mismatch and NaN at the start of the index → `as_unit('ns')`, bfill.
3. Circuit-locked stocks made backtest fills too optimistic → added lock handling.
4. Month-end scheduling catch-up bug → rewritten with key_now / key_prev.
5. Raw vs adjusted prices mixed → breakeven triggered on day 1. Now `P["adj"]` is used everywhere.
6. A run at 13:31 IST processed a partial day's data → state restored; no processing before 16:30 IST.
7. Gmail "connection unexpectedly closed" → new app password, plus a fallback to port 587.
8. yfinance "database is locked" → private cache folder plus retries.
9. Deposit kept redeploying every day (a short-circuit `or` meant pending_deploy was never cleared) → explicit pop.
10. Withdrawals triggered stock swaps → `deploy_swap` flag.
11. Telegram webhook failures could make Telegram retry forever → the Worker never fails on Telegram errors.
12. Deploy step's git pull failed on files the build edits → stash first.

**Found by the 10-year end-to-end replay (`research/e2e_sim.py`):**

13. When the crash rule flipped, the system sized for 5 stocks while holding 10 → it bought instead of trimming. Now it re-picks the stocks, and resize-only days split the money over the stocks actually held.
14. On swap days, kept winners are overweight → new buys planned ~6% more than the cash available (Kite would reject them). **Buys are now capped to cash + today's sell money (counted at the limit price).**
15. A held stock with no price (suspended) crashed the run → market sell; its value isn't counted as cash until it actually sells.
16. When breakout stocks grew, rebalancing "moved" ₹1.8L that wasn't cash → money locked in breakout stocks can't move.
17. Splits and bonuses (e.g. GOLDBEES 1:100 in Dec 2019) looked like a −35% to −99% crash → detect and rescale shares, prices, stops and open orders. Stop GTTs need re-setting by hand.
18. A tiny top-up (e.g. from an old-holding sale) triggered a full reshuffle → additions under 5% wait for the next rebalance.

## 9. How to test before pushing changes
- `python research/e2e_sim.py 2016-06-01 2026-09-30 live` (and `paper`). It needs the offline panel in `/home/claude/work` and `/home/claude/data_dl`. If those are missing (a fresh session), rebuild them or test on a smaller date range. **It must print `PROBLEMS: 0`.**
- `python -m tsys.run --offline 2026-03-16 --dry-run --member aparna`, then **`git checkout -- state`**, because a dry run still writes state.
- Hub: `npx wrangler dev` with a local `.dev.vars`; post a fake `/api/push`, then load `/b/...` and `/?k=`.
- **Never push between 19:00 and ~20:30 IST** while the nightly run may be going. Check with `gh api repos/buildwithab/family-trader/actions/workflows/daily.yml/runs?per_page=1`.

## 10. Open items
- Dad's chat ID → set `active: true`.
- DDPI, then a test basket, then go live.
- Optional: WhatsApp nudge (secrets `CALLMEBOT_KEY`, `WHATSAPP_PHONE`).
- Brother and sister accounts later.
