# Mutual funds – plan and brief for the separate MF chat

Status: **planning, nothing built yet.** This work is separate from the stock system (`claude/family-trader-playbook.md`). Reuse its pieces (Telegram bot, Cloudflare hub, GitHub Actions) but keep a separate repo, state and messages.

## Goal
Long-term wealth only, no short-term trading. An "advisor in the background" that stays quiet unless something needs doing. Aswin doesn't want to watch markets. It must handle a ₹5k SIP and lump sums of ₹1L, ₹10L, ₹50L and a ₹1Cr portfolio.

## Principles (decided)
- Direct plans only (lower expense ratio). Buy through Zerodha Coin, MF Central or the AMC sites.
- Asset allocation drives results. Fund picking matters less. Few funds: 2–4 is enough, never 10.
- The stock system already holds small and midcap momentum stocks. So the MF core should lean **large-cap / index**, to avoid doubling the same risk.
- Rebalance with new money first (no tax). Sell only when drift is large. Use the ₹1.25L tax-free long-term gains each financial year.
- Keep the emergency fund (6 months' expenses) outside this, in a liquid fund or the bank.

## Six ways to approach it
| # | Approach | What it is | Best for | Rebalance |
|---|---|---|---|---|
| 1 | **One fund, set and forget** | 100% in a Nifty 50 index fund (or a flexi-cap fund) | ₹5k SIP start, zero effort | None |
| 2 | **Core index mix** ⭐ | 2–3 index funds: Nifty 50 + Midcap 150 (+ gold) at fixed weights | Most cases; ₹10k SIP and up | Yearly check, or when off by 5+ points |
| 3 | **Core + satellite** | 70–80% index core + 20–30% one or two active funds (flexi cap / small cap) | People who want some active upside | Yearly; drop the active fund if it trails its index 3 years running |
| 4 | **Asset allocation with a glide path** | Equity/debt/gold targets (e.g. 70/20/10), slowly shifting toward debt near a goal | ₹50L–₹1Cr+, or a dated goal | Yearly plus drift bands |
| 5 | **Rules-based tactical** | Factor index funds (e.g. Nifty 200 Momentum 30 index fund) and/or our Nifty-vs-Gold switch rule using index funds | More return, more tracking pain | Monthly signal, few trades. **Must be backtested and paper-tested first** (house rule) |
| 6 | **Hand-off** | A SEBI-registered fee-only advisor (RIA) or a robo tool | ₹50L+ when you want a human accountable | Their schedule |

**Recommendation:** start with **2** (or **1** while it's just ₹5k). Add **4**'s debt and gold part once the portfolio passes about ₹25–50L. Test **5** in the MF chat before using it with real money.

## Starting mixes (examples; choose actual funds in the MF chat using live data)
- **₹5,000/month:** 100% Nifty 50 index fund (direct). Add a second fund once the SIP reaches ₹10k.
- **₹10,000/month:** 60% Nifty 50 index, 25% Nifty Midcap 150 index, 15% flexi cap or gold.
- **Choosing a fund:** lowest expense ratio and tracking error in the category, a big AMC, assets above ₹1,000 Cr. Avoid NFOs, sector/theme funds and regular plans.

## Lump sums
Our stock research found lump sum vs spread over 3/6/12 months makes no real difference; lump sum came out ahead in 57–59% of start dates. So:
- **₹1L:** invest at once, using the money to fix whichever fund is most underweight.
- **₹10L:** at once, or a 3-month STP (park it in a liquid fund, then move a third each month) if a drop right after would bother you.
- **₹50L:** fix the asset allocation first (e.g. 70/20/10). Move the equity part over 3–6 months by STP. Debt and gold can go in at once.
- **₹1Cr:** same as ₹50L, plus:
  - split across family members' names where it's genuinely their money, so each person gets their own ₹1.25L tax-free gains
  - check yearly for tax harvesting
  - consider a one-time fee-only RIA review

## Rebalancing rule (simple and effective)
- Check monthly; act rarely.
- **Act when any part is 5+ percentage points off target** (or 25% off in relative terms for small parts). Otherwise do nothing.
- Fix it with SIP or new money first. Sell only if that isn't enough. Prefer selling units held over 12 months and stay within the ₹1.25L tax-free gains each FY.
- March: if there are unbooked long-term gains, an optional ping to sell and buy back to use the ₹1.25L.
- Fund review once a year: replace a fund only if it consistently trails its index or category (3 years), its expense ratio jumps, or the fund manager or mandate changes.

## Tax facts to build on (verified Dec 2026; recheck each Budget)
- Equity funds: under 12 months taxed at 20%; over 12 months at 12.5% on gains above ₹1.25L per FY. Debt funds bought after 1 Apr 2023: taxed at your slab rate, whatever the holding period. Gold ETFs/funds: 12.5% long-term after 12 months.

## Data: how the system will see the portfolio
- **Holdings:** the CAS (Consolidated Account Statement) PDF from CAMS/KFintech or MF Central. It's emailed on request and password-protected with the PAN. Send it to the bot (same flow as the Kite holdings file) and parse it with `casparser` (Python).
- **NAVs:** AMFI's free daily NAV file (`portal.amfiindia.com/spages/NAVAll.txt`), or `mfapi.in` for history (free).
- **Fund facts (expense ratio, category):** AMFI or AMC factsheets. Refresh yearly.

## What to build (in the MF chat)
- **Repo `family-mf`** (separate), with a monthly GitHub Action plus a check on the day after a CAS arrives.
  - Reads the CAS from the hub, gets NAVs from AMFI, computes the allocation vs target, drift, XIRR and gains by holding period.
  - Sends a message **only** when something needs doing: rebalance, SIP change, fund review flag, March tax ping, a lump sum to place. Plus a short quarterly "all fine" report card.
- Reuse the Telegram bot and hub with a `/mf` caption or command. Store state per person.
- Before trusting it: backtest the rebalancing rule and any tactical rule on AMFI NAV history, then paper-run it for a couple of months.

## Questions to settle at the start of the MF chat
- Whose money and whose PAN (one portfolio or per person)? Current funds, if any (send the CAS)? Monthly SIP amount and any planned lump sums? Target equity/debt/gold split (age 28, 20–30-year horizon → 80–90% equity is reasonable)? Any dated goals (house, plot construction)?
