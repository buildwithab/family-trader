"""Per-member ledger and order generation.

No broker API: the system assumes each instruction is carried out as sent and infers fills from
the next day's prices (buy GTT triggered if the day's high crosses the trigger; stop hit if the low
crosses the stop). Members confirm or correct via the bot, and a monthly holdings upload reconciles.
"""
from __future__ import annotations
import json, math, os
from dataclasses import dataclass, field
import numpy as np, pandas as pd

SLEEVES = ("momentum", "vcp", "dual")


def tick(x: float, up: bool) -> float:
    """Round to NSE's 5-paise tick, away from the market for limit orders."""
    t = 0.05
    return round((math.ceil(x / t) if up else math.floor(x / t)) * t, 2)


@dataclass
class Order:
    member: str
    sleeve: str
    kind: str          # BUY / SELL / GTT_BUY / GTT_STOP / MODIFY_STOP / CANCEL_GTT
    sym: str
    qty: int
    price: float | None = None     # limit price or GTT trigger
    stop: float | None = None
    stop_ref: float | None = None  # VCP: low of the last contraction (stop recomputed from the actual fill)
    note: str = ""


class Ledger:
    def __init__(self, member: dict, path: str):
        self.m = member
        self.path = path
        if os.path.exists(path):
            with open(path) as f:
                self.s = json.load(f)
        else:
            self.s = {"units": 0.0, "crash_mode": False, "last_monthly": None, "last_annual": None,
                      "dual_choice": None, "nav": [], "flows": [],
                      "sleeves": {k: {"cash": 0.0, "positions": {}} for k in SLEEVES},
                      "vcp_pending": [], "vcp_exit_flags": [], "open_orders": []}

    # ---------- valuation ----------
    def value(self, prices: dict) -> dict:
        out = {}
        for k in SLEEVES:
            sl = self.s["sleeves"][k]
            v = sl["cash"]
            for sym, p in sl["positions"].items():
                px = prices.get(sym)
                if px is None or (isinstance(px, float) and np.isnan(px)):
                    px = p.get("last", p["avg"])
                p["last"] = float(px)
                v += p["qty"] * float(px)
            out[k] = v
        out["total"] = sum(out[k] for k in SLEEVES)
        return out

    def nav_per_unit(self, prices) -> float:
        tot = self.value(prices)["total"]
        return tot / self.s["units"] if self.s["units"] > 0 else 100.0

    # ---------- money in / out ----------
    def deposit(self, amount: float, date: str, prices: dict, weights: dict):
        nav = self.nav_per_unit(prices)
        self.s["units"] += amount / nav
        for k in SLEEVES:
            self.s["sleeves"][k]["cash"] += amount * weights[k]
        self.s["flows"].append({"date": date, "amount": amount, "nav": nav})
        self.s["pending_deploy"] = True   # momentum/dual top-ups on the next run

    # ---------- bookkeeping for fills ----------
    def fill_buy(self, sleeve, sym, qty, px, date, **extra):
        sl = self.s["sleeves"][sleeve]
        cost = qty * px * 1.0012
        sl["cash"] -= cost
        p = sl["positions"].get(sym)
        if p:
            p["avg"] = (p["avg"] * p["qty"] + cost) / (p["qty"] + qty); p["qty"] += qty
        else:
            sl["positions"][sym] = {"qty": qty, "avg": cost / qty, "date": date, **extra}

    def fill_sell(self, sleeve, sym, qty, px, date, reason=""):
        sl = self.s["sleeves"][sleeve]
        p = sl["positions"][sym]
        qty = min(qty, p["qty"])
        sl["cash"] += qty * px * (1 - 0.00104) - 15.93
        p["qty"] -= qty
        if p["qty"] <= 0:
            del sl["positions"][sym]
        self.s.setdefault("closed", []).append({"sleeve": sleeve, "sym": sym, "qty": qty, "exit": px,
                                                "avg": p["avg"], "date": date, "reason": reason})

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w") as f:
            json.dump(self.s, f, indent=1, default=str)
