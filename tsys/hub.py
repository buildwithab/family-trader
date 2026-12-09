"""Link to the Cloudflare hub (Telegram buttons, one-tap Kite page, dashboard). Every call is best-effort:
if the hub is down or not deployed yet, the nightly message still goes out exactly as before."""
from __future__ import annotations
import hashlib, logging, os
log = logging.getLogger(__name__)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _h(label, n):
    tok = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    return hashlib.sha256(f"{label}|{tok}".encode()).hexdigest()[:n] if tok else ""


def url():
    u = os.environ.get("HUB_URL")
    if not u:
        try:
            u = open(os.path.join(ROOT, "config/hub_url.txt")).read().strip()
        except OSError:
            u = ""
    return u.rstrip("/") if u.startswith("https://") and _h("hub", 64) else ""


def _req(method, path, **kw):
    import requests
    r = requests.request(method, url() + path, headers={"authorization": "Bearer " + _h("hub", 64)}, timeout=20, **kw)
    r.raise_for_status()
    return r.json()


def inbox():
    """{'deposits': [...], 'holdings': {member_id: {name, b64, date, at}}}"""
    if not url(): return {}
    try:
        return _req("GET", "/api/inbox")
    except Exception as e:
        log.warning("hub inbox unavailable: %s", e); return {}


def push(members, snapshots):
    if not url(): return
    try:
        _req("POST", "/api/push", json={"members": members, "snapshots": snapshots}); log.info("hub updated")
    except Exception as e:
        log.warning("hub push failed: %s", e)


def buttons(member_id, date, has_actions):
    u = url()
    if not u: return None
    k = _h("dash", 20)
    rows = []
    if has_actions:
        rows.append([{"text": "📲 Open orders (one tap to Kite)", "url": f"{u}/b/{member_id}/{date}?k={k}"}])
        rows.append([{"text": "✅ Done", "callback_data": f"d|{member_id}|{date}"},
                     {"text": "❌ Skipped", "callback_data": f"s|{member_id}|{date}"}])
    rows.append([{"text": "📊 Family dashboard", "url": f"{u}/?k={k}"}])
    return {"inline_keyboard": rows}


def snapshot(m, L, D, val, nav, orders, text):
    sl = {}
    for k, s in L.s["sleeves"].items():
        sl[k] = {"cash": s["cash"], "value": val.get(k, s["cash"]),
                 "positions": {sym: {"qty": p["qty"], "avg": p["avg"], "last": p.get("last", p["avg"])} for sym, p in s["positions"].items()}}
    return {"id": m["id"], "name": m["name"], "mode": m.get("mode", "paper"), "profile": m.get("profile"),
            "date": str(D.date()), "total": val["total"], "nav": nav, "crash_mode": bool(L.s.get("crash_mode")),
            "invested": sum(f["amount"] for f in L.s.get("flows", [])), "nav_series": L.s["nav"][-500:],
            "sleeves": sl, "orders": orders, "text": text, "reports": L.s.get("reports", [])[-12:],
            "legacy": L.s.get("legacy", {})}


def member_meta(m):
    ids = m.get("telegram_chat_id") or []
    ids = ids if isinstance(ids, list) else [ids]
    return {"id": m["id"], "name": m["name"], "mode": m.get("mode", "paper"), "chat_ids": [str(i) for i in ids],
            "kite_api_key": m.get("kite_api_key", "")}
