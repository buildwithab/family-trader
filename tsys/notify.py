"""Message rendering and delivery (Telegram + email). Without secrets, messages go to ./outbox/."""
from __future__ import annotations
import html, os, smtplib, ssl, logging
from email.mime.text import MIMEText

log = logging.getLogger(__name__)
SLEEVE_NAME = {"momentum": "Momentum", "vcp": "Breakout (VCP)", "dual": "Nifty/Gold", "legacy": "Old holding"}


def _rs(x):
    return f"₹{x:,.0f}"


def render(member, D, val, nav, state, orders, msgs, info, news=None, tip=None, hub=False, legacy=None, report=None) -> str:
    e = html.escape
    L = [f"<b>{e(member['name'])} · {D:%a %d %b %Y}</b>"]
    old_sells = [o for o in orders if o.get("sleeve") == "legacy"]
    orders = [o for o in orders if o.get("sleeve") != "legacy"]
    if member.get("mode", "paper") != "live":
        L.append("📝 <b>PAPER RUN – do NOT place the system's orders.</b> Just check they make sense."
                 + (" (The <b>old holdings</b> sells below ARE real.)" if old_sells else ""))
    L.append(f"Value {_rs(val['total'])} · NAV {nav:.2f}" + (" · 🔻 crash rule ON" if state.get("crash_mode") else ""))
    if old_sells:
        L.append("\n<b>🧹 Old holdings – sell tomorrow 9:15 (real orders)</b>")
        for o in old_sells:
            L.append(f"🔴 SELL {e(o['sym'])} × {o['qty']} · limit {o['price']:.2f} <i>(weak: bottom 40% strength and below its 200-day avg)</i>")
    mkt = [o for o in orders if o["kind"] in ("SELL", "BUY")]
    gtt = [o for o in orders if o["kind"] == "GTT_BUY"]
    stops = [o for o in orders if o["kind"] in ("GTT_STOP", "MODIFY_STOP")]
    if not (mkt or gtt or stops or old_sells):
        L.append("\n✅ Nothing to do today.")
    if mkt:
        L.append("\n<b>1) Tomorrow 9:15 – Kite orders (CNC)</b>")
        for o in sorted(mkt, key=lambda o: o["kind"] != "SELL"):  # sells first
            px = f"limit {o['price']:.2f}" if o.get("price") else "MARKET at open"
            L.append(f"{'🔴 SELL' if o['kind']=='SELL' else '🟢 BUY'} {e(o['sym'])} × {o['qty']} · {px} <i>({SLEEVE_NAME[o['sleeve']]}: {e(o['note'])})</i>")
    if gtt:
        L.append("\n<b>2) Tonight – set buy GTTs</b>")
        for o in gtt:
            L.append(f"⏫ {e(o['sym'])} × {o['qty']} · trigger {o['price']:.2f} · {e(o['note'])}\n    planned stop {o['stop']:.2f}")
    if stops:
        L.append("\n<b>3) Stop-loss GTTs</b>")
        for o in stops:
            verb = "SET" if o["kind"] == "GTT_STOP" else "MOVE"
            L.append(f"🛡 {verb} stop {e(o['sym'])} × {o['qty']} · trigger {o['price']:.2f} (limit 1% below) · {e(o['note'])}")
    if msgs:
        L.append("\n<b>Notes</b>")
        L += [e(m) for m in msgs]
    if info:
        w = info["weights"]
        L.append(f"\n<i>Month-end: Nifty/Gold → {info['dual_choice']} · split M/V/NG "
                 f"{w['momentum']:.0%}/{w['vcp']:.0%}/{w['dual']:.0%} · {info['momentum_n']} momentum stocks</i>")
    if report:
        L.append(report)
    if legacy:
        lg = legacy
        weak = [x for x in lg if x["grade"] == "WEAK"]
        strong = [x for x in lg if x["grade"] == "STRONG"]
        L.append("\n<b>Old holdings check (outside the system)</b>")
        L.append(f"{len(strong)} strong · {sum(x['grade']=='OK' for x in lg)} ok · {len(weak)} weak")
        if weak and not old_sells:
            L.append("Weak (bottom 40% strength + below 200-day avg) – consider selling:")
            L += [f"  ⚠️ {e(x['sym'])} × {x['qty']} (≈₹{x['qty']*x['price']:,.0f}, strength {x['rs']})" for x in weak]
        if strong:
            L.append("Strong (would qualify for momentum): " + ", ".join(e(x["sym"]) for x in strong))
    if news:
        L.append("\n<b>📰 Market today</b>")
        L += [f"• {e(h)}" for h in news[:2]]
    if tip and not (mkt or gtt or stops or old_sells):
        L.append(f"\n💡 {e(tip)}")
    if mkt or gtt or stops or old_sells:
        L.append("\nTap ✅ Done / ❌ Skipped below once handled." if hub else "\nReply ✅ done / ❌ skipped once placed.")
    return "\n".join(L)


def send_telegram(token, chat_id, text, buttons=None):
    import requests
    chunks = [text[i:i + 3900] for i in range(0, len(text), 3900)]
    for n, chunk in enumerate(chunks):
        body = {"chat_id": chat_id, "text": chunk, "parse_mode": "HTML", "disable_web_page_preview": True}
        if buttons and n == len(chunks) - 1:
            body["reply_markup"] = buttons
        r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage", json=body, timeout=30)
        if not r.ok and "reply_markup" in body:   # never lose the message because of a button problem
            log.warning("telegram rejected buttons (%s), sending without", r.text[:200])
            body.pop("reply_markup"); r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage", json=body, timeout=30)
        r.raise_for_status()


def send_email(to, subject, text):
    host, user, pw = os.environ.get("SMTP_HOST", "smtp.gmail.com"), os.environ.get("SMTP_USER"), os.environ.get("SMTP_PASS")
    if not (user and pw and to):
        raise RuntimeError("email not configured")
    body = text.replace("<b>", "").replace("</b>", "").replace("<i>", "").replace("</i>", "")
    msg = MIMEText(html.unescape(body), "plain", "utf-8")
    msg["Subject"], msg["From"], msg["To"] = subject, user, to
    pw = pw.replace(" ", "")  # Google shows app passwords in groups of 4; spaces are not part of it
    errors = []
    try:
        with smtplib.SMTP_SSL(host, 465, context=ssl.create_default_context(), timeout=30) as s:
            s.login(user, pw); s.send_message(msg); return
    except Exception as e:
        errors.append(f"465/SSL: {type(e).__name__}: {e}")
    try:
        with smtplib.SMTP(host, 587, timeout=30) as s:
            s.ehlo(); s.starttls(context=ssl.create_default_context()); s.ehlo()
            s.login(user, pw); s.send_message(msg); return
    except Exception as e:
        errors.append(f"587/STARTTLS: {type(e).__name__}: {e}")
    raise RuntimeError(" | ".join(errors))


def deliver(member, text, dry_run=True, buttons=None):
    """Send on every configured channel; one channel failing never blocks the other."""
    os.makedirs("outbox", exist_ok=True)
    with open(f"outbox/{member['id']}.txt", "w") as f:
        f.write(text)
    if dry_run:
        log.info("dry run for %s: message saved to outbox only", member["id"])
        return
    sent = 0
    as_list = lambda x: [] if not x else (x if isinstance(x, list) else [x])
    tok = os.environ.get("TELEGRAM_BOT_TOKEN")
    for cid in as_list(member.get("telegram_chat_id")):
        try:
            send_telegram(tok, cid, text, buttons); sent += 1; log.info("telegram sent to %s", cid)
        except Exception as e:
            log.error("telegram failed for %s/%s: %s", member["id"], cid, e)
    for to in as_list(member.get("email")):
        try:
            send_email(to, f"Trading actions – {member['name']}", text); sent += 1; log.info("email sent to %s", to)
        except Exception as e:
            log.error("email failed for %s/%s: %s", member["id"], to, e)
    if os.environ.get("CALLMEBOT_KEY") and os.environ.get("WHATSAPP_PHONE"):
        try:
            send_whatsapp_nudge(member, text, tok); log.info("whatsapp nudge sent")
        except Exception as e:
            log.error("whatsapp nudge failed: %s", e)
    if sent == 0:
        raise RuntimeError(f"no channel delivered for {member['id']}")


def send_whatsapp_nudge(member, text, tg_token):
    """Short heads-up on WhatsApp (CallMeBot: free, own number only, plain text, no buttons).
    Deliberately carries no amounts, holdings or private links – only what kind of day it is and a link to the bot."""
    import requests, urllib.parse
    acts = sum(text.count(k) for k in ("🟢 BUY", "🔴 SELL", "GTT"))
    if acts:
        line = f"📈 {member['name']}: {acts} order{'s' if acts > 1 else ''} for tomorrow 9:15."
    elif "DATA PROBLEM" in text:
        line = f"⚠️ {member['name']}: data problem tonight, check Telegram."
    else:
        line = f"✅ {member['name']}: nothing to do today."
    bot = ""
    try:
        bot = requests.get(f"https://api.telegram.org/bot{tg_token}/getMe", timeout=15).json()["result"]["username"]
    except Exception:
        pass
    msg = line + (f"\nDetails and buttons: https://t.me/{bot}" if bot else "\nDetails and buttons in Telegram.")
    r = requests.get("https://api.callmebot.com/whatsapp.php", timeout=30, params={
        "phone": os.environ["WHATSAPP_PHONE"], "text": msg, "apikey": os.environ["CALLMEBOT_KEY"]})
    r.raise_for_status()
