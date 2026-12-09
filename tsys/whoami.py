"""Print the Telegram chat IDs of everyone who has messaged the bot (run once after each person sends /start)."""
import os, requests
tok = os.environ["TELEGRAM_BOT_TOKEN"]
r = requests.get(f"https://api.telegram.org/bot{tok}/getUpdates", timeout=30).json()
if not r.get("ok"):
    print("The bot now uses the Cloudflare hub: ask the person to send /id to the bot and it replies with their chat ID."); raise SystemExit
seen = {}
for u in r.get("result", []):
    m = u.get("message") or {}
    c = m.get("chat", {})
    if c: seen[c["id"]] = f"{c.get('first_name','')} {c.get('last_name','')} @{c.get('username','')}"
for cid, who in seen.items():
    print(cid, who)
if not seen:
    print("No messages yet: open your bot in Telegram, press Start, then run this again.")
