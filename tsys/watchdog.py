"""Morning check: alert if last night's run did not happen (so nobody trades on stale instructions)."""
import glob, json, os, sys, datetime as dt, requests
today = dt.date.today()
prev = today - dt.timedelta(days=1)
while prev.weekday() >= 5:
    prev -= dt.timedelta(days=1)
stale = []
for f in glob.glob("state/*.json"):
    s = json.load(open(f))
    last = s.get("last_run")
    if not last or dt.date.fromisoformat(last) < prev:
        stale.append(f"{os.path.basename(f)[:-5]}: last run {last}")
if stale:
    msg = ("⏰ Watchdog: last night's trading run is missing (" + ", ".join(stale) +
           "). It may have been an exchange holiday; otherwise check GitHub → Actions before 9:15.")
    tok, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("ADMIN_CHAT_ID")
    if tok and chat:
        requests.post(f"https://api.telegram.org/bot{tok}/sendMessage", json={"chat_id": chat, "text": msg}, timeout=30)
    print(msg); sys.exit(1)
print("ok")
