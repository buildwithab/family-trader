"""Market data. Two providers with the same output:
  YahooProvider - live use (GitHub Actions); adjusted daily OHLCV for the NSE universe.
  PanelProvider - offline: the survivorship-free panel used in the backtests (for testing).
Output: dict of wide DataFrames (dates x symbols): adj, open, high, low, close, tov  (all adjusted, tov in Rs)
"""
from __future__ import annotations
import io, time, logging
import numpy as np, pandas as pd

log = logging.getLogger(__name__)
NSE_EQUITY_LIST = "https://archives.nseindia.com/content/equities/EQUITY_L.csv"


def _frames_from_long(df: pd.DataFrame) -> dict:
    out = {}
    for k in ["open", "high", "low", "close", "volume"]:
        out[k] = df.pivot(index="date", columns="sym", values=k).sort_index()
    out["adj"] = out["close"]
    out["tov"] = out["close"] * out["volume"]
    return {k: out[k] for k in ["adj", "open", "high", "low", "close", "tov"]}


class YahooProvider:
    def __init__(self, universe_file: str | None = "config/universe.csv", period: str = "2y"):
        self.universe_file = universe_file
        self.period = period

    def universe(self) -> list[str]:
        import requests
        try:
            r = requests.get(NSE_EQUITY_LIST, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
            r.raise_for_status()
            df = pd.read_csv(io.StringIO(r.text))
            df.columns = [c.strip() for c in df.columns]
            syms = df.loc[df["SERIES"].str.strip().isin(["EQ", "BE"]), "SYMBOL"].str.strip().tolist()
            if len(syms) > 1000:
                return syms
        except Exception as e:  # NSE often blocks cloud servers
            log.warning("NSE equity list unavailable (%s); using %s", e, self.universe_file)
        return pd.read_csv(self.universe_file)["symbol"].tolist()

    def stocks(self, symbols: list[str] | None = None, chunk: int = 150) -> dict:
        import tempfile, yfinance as yf
        # a private cache folder avoids the 'database is locked' errors seen with parallel downloads
        yf.set_tz_cache_location(tempfile.mkdtemp(prefix="yfcache"))
        symbols = symbols or self.universe()
        rows = []
        for i in range(0, len(symbols), chunk):
            part = [s + ".NS" for s in symbols[i:i + chunk]]
            for attempt in range(3):
                try:
                    d = yf.download(part, period=self.period, auto_adjust=True, group_by="ticker",
                                    threads=True, progress=False)
                    break
                except Exception as e:
                    log.warning("yfinance chunk %d failed (%s), retry %d", i, e, attempt + 1)
                    time.sleep(5 * (attempt + 1))
            else:
                continue
            missing = [t for t in part if t not in d.columns.get_level_values(0) or d[t].dropna(how="all").empty]
            if len(missing) > 0.2 * len(part):  # many failures in one chunk: retry those once, one by one is too slow
                try:
                    d2 = yf.download(missing, period=self.period, auto_adjust=True, group_by="ticker", threads=False, progress=False)
                    d = pd.concat([d.drop(columns=[c for c in missing if c in d.columns.get_level_values(0)], level=0), d2], axis=1)
                except Exception as e:
                    log.warning("retry of %d symbols failed: %s", len(missing), e)
            for t in part:
                if t not in d.columns.get_level_values(0):
                    continue
                x = d[t].dropna(how="all")
                if x.empty:
                    continue
                x = x.rename(columns=str.lower).reset_index().rename(columns={"Date": "date"})
                x["sym"] = t[:-3]
                rows.append(x[["date", "sym", "open", "high", "low", "close", "volume"]])
        if not rows:
            raise RuntimeError("no stock data downloaded")
        df = pd.concat(rows)
        df["date"] = pd.to_datetime(df["date"]).dt.tz_localize(None).dt.normalize()
        return _frames_from_long(df)

    def etf_prices(self, syms, date=None) -> dict:
        out = {}
        for s in syms:
            try:
                ser = self.series(s + ".NS")
                if date is not None:
                    ser = ser.loc[: pd.Timestamp(date)]
                out[s] = float(ser.iloc[-1])
            except Exception as e:
                log.warning("no price for %s: %s", s, e)
        return out

    def series(self, ticker: str) -> pd.Series:
        import yfinance as yf
        d = yf.download(ticker, period="5y", auto_adjust=True, progress=False)
        s = d["Close"]
        if isinstance(s, pd.DataFrame):
            s = s.iloc[:, 0]
        s.index = pd.to_datetime(s.index).tz_localize(None).normalize()
        return s.dropna()


class PanelProvider:
    """Offline provider over the backtest panel; `asof` cuts data to a past date (no look-ahead)."""
    def __init__(self, panel="/home/claude/work/panel.npz", asof=None,
                 index_csv="/home/claude/data_dl/nsedata/daily/indices/IDX_NSEI.csv",
                 gold_csv="/home/claude/data_dl/nsedata/daily/extra/GOLDBEES.NS.csv"):
        self.panel, self.asof, self.index_csv, self.gold_csv = panel, asof, index_csv, gold_csv

    def stocks(self, symbols=None) -> dict:
        p = np.load(self.panel)
        d = pd.DatetimeIndex(pd.to_datetime(p["dates"])).as_unit("ns")
        s = p["syms"]
        P = {k: pd.DataFrame(p[k], index=d, columns=s) for k in ["adj", "open", "high", "low", "close", "tov"]}
        if self.asof is not None:
            P = {k: v.loc[: pd.Timestamp(self.asof)] for k, v in P.items()}
        return P

    def etf_prices(self, syms, date) -> dict:
        y = pd.Timestamp(date).year
        x = pd.read_csv(f"/home/claude/data_dl/Indian_Stocks_Analysis/dataset/nse_daily/{y}.csv.gz")
        x = x[x.symbol.isin(syms) & (x.date <= str(pd.Timestamp(date).date()))]
        return x.sort_values("date").groupby("symbol").close.last().to_dict()

    def series(self, ticker: str) -> pd.Series:
        f = self.index_csv if ticker.startswith("^") else self.gold_csv
        x = pd.read_csv(f)
        dc = "date" if "date" in x.columns else "Date"
        x[dc] = pd.to_datetime(x[dc])
        s = x.set_index(dc)["close"]
        s = s[~s.index.duplicated()]
        s.index = pd.DatetimeIndex(s.index).as_unit("ns")
        if self.asof is not None:
            s = s.loc[: pd.Timestamp(self.asof)]
        return s.dropna()


def health_check(P: dict, expected_last: pd.Timestamp | None = None, min_coverage: float = 0.6) -> list[str]:
    """Return a list of problems; empty list = data looks fine."""
    problems = []
    last = P["adj"].index[-1]
    if expected_last is not None and last < expected_last:
        problems.append(f"latest data is {last.date()}, expected {expected_last.date()}")
    recent = P["adj"].iloc[-21:]
    active = recent.notna().any()
    cov = P["adj"].iloc[-1][active].notna().mean() if active.any() else 0
    if cov < min_coverage:
        problems.append(f"only {cov:.0%} of active stocks have a price for {last.date()}")
    if active.sum() < 500:
        problems.append(f"only {int(active.sum())} stocks traded in the last month (expected 1500+)")
    return problems
