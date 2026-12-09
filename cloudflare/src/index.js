// Family trading hub (Cloudflare Worker + KV).
//  POST /tg              Telegram webhook: ✅ Done / ❌ Skipped buttons, /add, /status, /id
//  POST /api/push        nightly run uploads each member's snapshot (Bearer HUB_SECRET)
//  GET  /api/inbox       nightly run reads money added via Telegram (Bearer HUB_SECRET)
//  GET  /b/<id>/<date>   one-tap Kite basket for that day's orders (?k=DASH_KEY)
//  GET  /kite/done       where Kite sends you back after placing the basket
//  GET  /                family dashboard (?k=DASH_KEY)
// No broker login, no passwords: Kite asks the account holder to log in and confirm every order.

const KITE_BASKET = "https://kite.zerodha.com/connect/basket";

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    const p = url.pathname;
    try {
      if (p === "/tg" && req.method === "POST") return await telegram(req, env);
      if (p === "/api/push" && req.method === "POST") return await push(req, env);
      if (p === "/api/inbox") return await inbox(req, env);
      if (p === "/kite/done") return page("Sent to Kite", `<div class="card"><h2>Done</h2><p>Status from Kite: <b>${esc(url.searchParams.get("status") || "unknown")}</b>.</p><p>Check <b>Orders</b> in the Kite app. Then tap ✅ Done in Telegram.</p></div>`);
      if (p.startsWith("/b/")) return await basket(url, env);
      if (p === "/" || p === "/d") return await dashboard(url, env);
      if (p === "/health") return new Response("ok");
      return new Response("not found", { status: 404 });
    } catch (e) {
      return new Response("error: " + e.message, { status: 500 });
    }
  },
};

// ------------------------------------------------------------------ helpers
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const rs = (x) => "₹" + Math.round(x || 0).toLocaleString("en-IN");
const authed = (req, env) => req.headers.get("authorization") === "Bearer " + env.HUB_SECRET;
const keyOk = (url, env) => url.searchParams.get("k") === env.DASH_KEY;
const json = (o, s = 200) => new Response(JSON.stringify(o), { status: s, headers: { "content-type": "application/json" } });
const nowIST = () => new Date(Date.now() + 5.5 * 3600e3).toISOString().replace("T", " ").slice(0, 16);

async function tg(env, method, body) {
  try {
    const r = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/${method}`, {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body),
    });
    return await r.json();
  } catch (e) { return { ok: false, error: String(e) }; }   // never fail the webhook (Telegram would retry)
}

async function members(env) {
  return (await env.HUB.get("members", "json")) || [];
}

function page(title, body) {
  return new Response(`<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>${esc(title)}</title><style>
:root{color-scheme:light dark;--bg:#f6f7f9;--card:#fff;--fg:#14161a;--mut:#6b7280;--line:#e5e7eb;--up:#0a7d3c;--dn:#c0262d;--acc:#2156d9}
@media(prefers-color-scheme:dark){:root{--bg:#0f1115;--card:#171a20;--fg:#e8eaee;--mut:#9aa3af;--line:#262b33;--up:#3fbf72;--dn:#ef5b61;--acc:#6b93ff}}
*{box-sizing:border-box}body{margin:0;font:15px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--fg)}
main{max-width:680px;margin:0 auto;padding:14px}h1{font-size:20px;margin:6px 0 12px}h2{font-size:17px;margin:0 0 6px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px;margin:0 0 12px}
.mut{color:var(--mut);font-size:13px}.big{font-size:26px;font-weight:650}.row{display:flex;justify-content:space-between;gap:8px;padding:5px 0;border-top:1px solid var(--line)}
.row:first-of-type{border-top:0}.up{color:var(--up)}.dn{color:var(--dn)}.pill{font-size:12px;padding:2px 8px;border-radius:99px;border:1px solid var(--line)}
button,.btn{display:block;width:100%;padding:14px;border:0;border-radius:12px;background:var(--acc);color:#fff;font-size:17px;font-weight:600;text-align:center;text-decoration:none;margin-top:10px}
button[disabled]{opacity:.45}pre{white-space:pre-wrap;font:13px/1.4 ui-monospace,monospace;margin:0}details summary{cursor:pointer;color:var(--acc)}
svg{display:block;width:100%;height:70px}
</style></head><body><main>${body}</main></body></html>`, { headers: { "content-type": "text/html; charset=utf-8" } });
}

// ------------------------------------------------------------------ data from the nightly run
async function push(req, env) {
  if (!authed(req, env)) return json({ error: "unauthorized" }, 401);
  const b = await req.json();
  if (b.members) await env.HUB.put("members", JSON.stringify(b.members));        // id, name, chat ids, mode, api key
  for (const s of b.snapshots || []) {
    await env.HUB.put(`snap:${s.id}`, JSON.stringify(s));
    await env.HUB.put(`orders:${s.id}:${s.date}`, JSON.stringify(s.orders || []), { expirationTtl: 60 * 86400 });
  }
  return json({ ok: true });
}

async function inbox(req, env) {
  if (!authed(req, env)) return json({ error: "unauthorized" }, 401);
  const holdings = {};
  for (const m of await members(env)) {
    const h = await env.HUB.get(`holdings:${m.id}`, "json");
    if (h) holdings[m.id] = h;
  }
  return json({ deposits: (await env.HUB.get("deposits", "json")) || [], holdings });
}

// ------------------------------------------------------------------ Telegram
async function telegram(req, env) {
  if (req.headers.get("x-telegram-bot-api-secret-token") !== env.TG_WEBHOOK_SECRET) return new Response("forbidden", { status: 403 });
  const u = await req.json();
  const ms = await members(env);
  const allowed = new Set(ms.flatMap((m) => (m.chat_ids || []).map(String)));

  if (u.callback_query) {
    const q = u.callback_query, chat = String(q.message?.chat?.id);
    if (!allowed.has(chat)) { await tg(env, "answerCallbackQuery", { callback_query_id: q.id, text: "Not allowed" }); return new Response("ok"); }
    const [act, id, date, amt, parts] = (q.data || "").split("|");
    if (act === "d" || act === "s") {
      const status = act === "d" ? "done" : "skipped";
      await env.HUB.put(`ack:${id}:${date}`, JSON.stringify({ status, at: nowIST(), by: q.from?.first_name || "" }), { expirationTtl: 400 * 86400 });
      await tg(env, "answerCallbackQuery", { callback_query_id: q.id, text: status === "done" ? "Marked done ✅" : "Marked skipped ❌" });
      const kb = (q.message.reply_markup?.inline_keyboard || []).filter((row) => !row.some((b) => b.callback_data));
      kb.push([{ text: (status === "done" ? "✅ Done" : "❌ Skipped") + " · " + nowIST().slice(11), callback_data: "noop" }]);
      await tg(env, "editMessageReplyMarkup", { chat_id: q.message.chat.id, message_id: q.message.message_id, reply_markup: { inline_keyboard: kb } });
    } else if (act === "addok") {
      const list = (await env.HUB.get("deposits", "json")) || [];
      const today = nowIST().slice(0, 10);
      list.push({ member: id, date: today, amount: Number(amt), spread_months: Number(parts) || 1, via: "telegram", at: nowIST() });
      await env.HUB.put("deposits", JSON.stringify(list));
      await tg(env, "answerCallbackQuery", { callback_query_id: q.id, text: "Saved" });
      await tg(env, "editMessageText", { chat_id: q.message.chat.id, message_id: q.message.message_id,
        text: `💰 Recorded ${Number(amt) < 0 ? "withdrawal" : "deposit"} of ${rs(Math.abs(amt))} for ${id}${Number(parts) > 1 ? ` (spread over ${parts} months)` : ""}. Tonight's message will have the orders.` });
    } else if (act === "addno") {
      await tg(env, "answerCallbackQuery", { callback_query_id: q.id, text: "Cancelled" });
      await tg(env, "editMessageText", { chat_id: q.message.chat.id, message_id: q.message.message_id, text: "Cancelled. Nothing recorded." });
    } else {
      await tg(env, "answerCallbackQuery", { callback_query_id: q.id });
    }
    return new Response("ok");
  }

  const m = u.message;
  if (!m) return new Response("ok");
  const chat = String(m.chat.id), text = (m.text || "").trim();
  const reply = (t, extra = {}) => tg(env, "sendMessage", { chat_id: m.chat.id, text: t, parse_mode: "HTML", ...extra });
  if (m.document) {
    if (!allowed.has(chat)) return new Response("ok");
    const mine = ms.filter((x) => (x.chat_ids || []).map(String).includes(chat));
    const cap = (m.caption || "").trim().toLowerCase();
    const who = mine.find((x) => cap.includes(x.id) || cap.includes(x.name.toLowerCase())) || (mine.length === 1 ? mine[0] : null);
    const name = m.document.file_name || "holdings.csv";
    if (!who) { await reply(`Whose holdings is this? Send it again with the name as the caption: ${mine.map((x) => x.id).join(" / ")}`); return new Response("ok"); }
    if (!/\.(csv|xlsx|xls)$/i.test(name) || m.document.file_size > 2e6) { await reply("Send the holdings file from Kite (CSV or Excel, under 2 MB)."); return new Response("ok"); }
    const f = await tg(env, "getFile", { file_id: m.document.file_id });
    if (!f.ok) { await reply("Couldn't download that file, please send it again."); return new Response("ok"); }
    const bin = new Uint8Array(await (await fetch(`https://api.telegram.org/file/bot${env.TELEGRAM_BOT_TOKEN}/${f.result.file_path}`)).arrayBuffer());
    let b = ""; for (let i = 0; i < bin.length; i += 0x8000) b += String.fromCharCode(...bin.subarray(i, i + 0x8000));
    await env.HUB.put(`holdings:${who.id}`, JSON.stringify({ name, b64: btoa(b), date: nowIST().slice(0, 10), at: nowIST() }));
    await reply(`📎 Got ${esc(who.name)}'s holdings file. Tonight's run will check it against the system and fix any differences.`);
    return new Response("ok");
  }
  if (!text) return new Response("ok");
  if (/^\/(id|start)\b/.test(text)) { await reply(`Your chat ID is <code>${chat}</code>.`); return new Response("ok"); }
  if (!allowed.has(chat)) return new Response("ok");
  const mine = ms.filter((x) => (x.chat_ids || []).map(String).includes(chat));

  if (/^\/status\b/.test(text)) {
    const lines = [];
    for (const x of mine) {
      const s = await env.HUB.get(`snap:${x.id}`, "json");
      if (s) lines.push(`<b>${esc(s.name)}</b> · ${s.date}\nValue ${rs(s.total)} · NAV ${s.nav.toFixed(2)}`);
    }
    await reply(lines.join("\n\n") || "No data yet.", { reply_markup: { inline_keyboard: [[{ text: "Open dashboard", url: `${env.HUB_URL}/?k=${env.DASH_KEY}` }]] } });
  } else if (/^\/(add|withdraw)\b/.test(text)) {
    // /add 100000            /add 1000000 3          /add aparna 50000          /withdraw 20000
    const parts = text.split(/\s+/).slice(1);
    let who = mine.length === 1 ? mine[0].id : null;
    if (parts[0] && isNaN(Number(parts[0].replace(/[,₹]/g, "")))) who = parts.shift().toLowerCase();
    let amt = Number((parts[0] || "").replace(/[,₹]/g, "").replace(/l(akh)?$/i, "e5"));
    const spread = Math.min(Math.max(parseInt(parts[1] || "1", 10) || 1, 1), 6);
    if (/^\/withdraw/.test(text)) amt = -Math.abs(amt);
    if (!who || !ms.some((x) => x.id === who) || !amt || !isFinite(amt)) {
      await reply("Use: <code>/add 100000</code>, <code>/add 1000000 3</code> (spread over 3 months), <code>/withdraw 20000</code>." +
        (mine.length > 1 ? `\nYou manage several accounts, so name one: <code>/add ${mine[0].id} 100000</code>` : ""));
    } else {
      await reply(`${amt > 0 ? "Add" : "Withdraw"} <b>${rs(Math.abs(amt))}</b> for <b>${esc(who)}</b>${spread > 1 ? ` over ${spread} months` : ""}?\n` +
        `Only confirm after the money is actually in (or ready to leave) the Kite account.`,
        { reply_markup: { inline_keyboard: [[{ text: "✅ Confirm", callback_data: `addok|${who}|-|${amt}|${spread}` }, { text: "Cancel", callback_data: "addno" }]] } });
    }
  } else if (/^\/help\b/.test(text)) {
    await reply("/status – current value\n/add 100000 – record money added\n/add 1000000 3 – add, spread over 3 months\n/withdraw 20000 – record a withdrawal\n/id – your chat ID");
  }
  return new Response("ok");
}

// ------------------------------------------------------------------ one-tap Kite basket
async function basket(url, env) {
  if (!keyOk(url, env)) return new Response("link expired or wrong", { status: 403 });
  const [, , id, date] = url.pathname.split("/");
  const ms = await members(env);
  const m = ms.find((x) => x.id === id);
  const orders = (await env.HUB.get(`orders:${id}:${date}`, "json")) || [];
  if (!m) return new Response("unknown account", { status: 404 });
  const old = orders.filter((o) => o.sleeve === "legacy");
  const mkt = orders.filter((o) => o.sleeve !== "legacy" && (o.kind === "BUY" || o.kind === "SELL")).sort((a, b) => (a.kind === "SELL" ? -1 : 1) - (b.kind === "SELL" ? -1 : 1));
  const gtts = orders.filter((o) => o.sleeve !== "legacy" && !(o.kind === "BUY" || o.kind === "SELL"));
  const live = m.mode === "live";
  const toItem = (o) => ({
    exchange: "NSE", tradingsymbol: o.sym, transaction_type: o.kind, quantity: o.qty, product: "CNC",
    order_type: o.price ? "LIMIT" : "MARKET", tag: "famtrader", ...(o.price ? { price: o.price } : {}),
  });
  const oldItems = old.map(toItem);
  const items = mkt.map((o) => ({
    exchange: "NSE", tradingsymbol: o.sym, transaction_type: o.kind, quantity: o.qty, product: "CNC",
    order_type: o.price ? "LIMIT" : "MARKET", tag: "famtrader", ...(o.price ? { price: o.price } : {}),
  }));
  const ack = await env.HUB.get(`ack:${id}:${date}`, "json");
  const list = mkt.map((o) => `<div class="row"><span class="${o.kind === "SELL" ? "dn" : "up"}">${o.kind} <b>${esc(o.sym)}</b> × ${o.qty}</span><span class="mut">${o.price ? "limit " + o.price.toFixed(2) : "market"}</span></div>`).join("");
  const glist = gtts.map((o) => `<div class="row"><span>${esc(o.kind.replace("_", " "))} <b>${esc(o.sym)}</b> × ${o.qty}</span><span class="mut">trigger ${o.price?.toFixed(2) ?? ""}</span></div>`).join("");
  const body = `<h1>${esc(m.name)} · orders for ${esc(date)}</h1>
${ack ? `<div class="card">Marked <b>${esc(ack.status)}</b> at ${esc(ack.at)}.</div>` : ""}
${!live ? `<div class="card"><b>📝 Paper mode.</b> Don't place these. The button stays off until the account is switched to live.</div>` : ""}
${old.length ? `<div class="card"><h2>🧹 Old holdings to sell (real)</h2>${old.map((o) => `<div class="row"><span class="dn">SELL <b>${esc(o.sym)}</b> × ${o.qty}</span><span class="mut">limit ${o.price.toFixed(2)}</span></div>`).join("")}
<form id="fo" method="post" action="${KITE_BASKET}"><input type="hidden" name="api_key" value="${esc(m.kite_api_key || "")}"><input type="hidden" name="data" id="dataold">
<button ${m.kite_api_key ? "" : "disabled"}>Open these sells in Kite</button></form><p class="mut">These are real even during the paper run.</p></div>` : ""}
<div class="card"><h2>System orders (${mkt.length})</h2>${list || '<p class="mut">None today.</p>'}
${mkt.length ? `<form id="f" method="post" action="${KITE_BASKET}"><input type="hidden" name="api_key" value="${esc(m.kite_api_key || "")}"><input type="hidden" name="data" id="data">
<button ${live && m.kite_api_key ? "" : "disabled"}>Open in Kite → review &amp; place</button></form>
<p class="mut">Kite opens with these orders filled in. You log in (if asked) and confirm each one. Sells are listed first. Outside market hours they go in as AMO (after-market orders).</p>` : ""}</div>
${gtts.length ? `<div class="card"><h2>Set these yourself in Kite → GTT</h2>${glist}<p class="mut">Kite's one-tap basket can't create GTTs.</p></div>` : ""}
<script>
const sets={f:[${JSON.stringify(items)},'data'],fo:[${JSON.stringify(oldItems)},'dataold']};
for(const [id,[its,field]] of Object.entries(sets)){const f=document.getElementById(id);
if(f)f.addEventListener('submit',()=>{const t=new Date(Date.now()+(330+new Date().getTimezoneOffset())*6e4),d=t.getDay(),mi=t.getHours()*60+t.getMinutes();
const open=d>0&&d<6&&mi>=555&&mi<930;document.getElementById(field).value=JSON.stringify(its.map(o=>({...o,variety:open?'regular':'amo'})));});}
</script>`;
  return page(`${m.name} orders`, body);
}

// ------------------------------------------------------------------ dashboard
function spark(nav) {
  if (!nav || nav.length < 2) return "";
  const v = nav.map((x) => x.nav / nav[0].nav);
  const n0 = nav.find((x) => x.nifty)?.nifty;
  const nf = n0 ? nav.map((x) => (x.nifty ? x.nifty / n0 : null)) : [];
  const all = v.concat(nf.filter((x) => x)), lo = Math.min(...all), hi = Math.max(...all), r = hi - lo || 1;
  const line = (arr) => arr.map((y, i) => (y == null ? null : `${(i / (arr.length - 1)) * 300},${66 - ((y - lo) / r) * 60}`)).filter(Boolean).join(" ");
  const col = v[v.length - 1] >= 1 ? "var(--up)" : "var(--dn)";
  return `<svg viewBox="0 0 300 70" preserveAspectRatio="none">${nf.length ? `<polyline fill="none" stroke="var(--mut)" stroke-width="1.5" stroke-dasharray="4 3" vector-effect="non-scaling-stroke" points="${line(nf)}"/>` : ""}<polyline fill="none" stroke="${col}" stroke-width="2" vector-effect="non-scaling-stroke" points="${line(v)}"/></svg>${nf.length ? '<div class="mut">solid: this account · dashed: Nifty 50</div>' : ""}`;
}
const pc = (x) => (x >= 0 ? "+" : "") + (x * 100).toFixed(1) + "%";
function reports(rs) {
  if (!rs || !rs.length) return "";
  return `<details><summary>Monthly report cards</summary>${rs.slice(-12).reverse().map((r) =>
    `<div class="row"><span>${esc(r.month)}</span><span><span class="${r.ret >= 0 ? "up" : "dn"}">${pc(r.ret)}</span> <span class="mut">Nifty ${pc(r.nifty)}</span></span></div>`).join("")}
${(() => { const r = rs[rs.length - 1]; return `<div class="row mut"><span>since ${esc(r.start)}</span><span>${pc(r.since)} vs Nifty ${pc(r.nifty_since)}</span></div>`; })()}</details>`;
}

async function dashboard(url, env) {
  if (!keyOk(url, env)) return page("Family portfolio", `<div class="card"><h2>Private</h2><p class="mut">Open this from the link in your Telegram message.</p></div>`);
  const ms = await members(env);
  let html = `<h1>Family portfolio</h1>`;
  let fam = 0;
  const cards = [];
  for (const m of ms) {
    const s = await env.HUB.get(`snap:${m.id}`, "json");
    if (!s) { cards.push(`<div class="card"><h2>${esc(m.name)}</h2><p class="mut">No data yet.</p></div>`); continue; }
    fam += s.total;
    const ack = await env.HUB.get(`ack:${m.id}:${s.date}`, "json");
    const acts = (s.orders || []).length;
    const ret = s.invested ? s.total / s.invested - 1 : 0;
    const sleeves = Object.entries(s.sleeves || {}).map(([k, sl]) => {
      const pos = Object.entries(sl.positions || {}).map(([sym, p]) => {
        const g = p.last / (p.avg || p.last) - 1;
        return `<div class="row"><span>${esc(sym)} <span class="mut">× ${p.qty}</span></span><span>${rs(p.qty * p.last)} <span class="${g >= 0 ? "up" : "dn"}">${(g * 100).toFixed(1)}%</span></span></div>`;
      }).join("");
      return `<details><summary>${esc({ momentum: "Momentum", vcp: "Breakout (VCP)", dual: "Nifty/Gold" }[k] || k)} · ${rs(sl.value)}</summary>${pos}<div class="row mut"><span>cash</span><span>${rs(sl.cash)}</span></div></details>`;
    }).join("");
    cards.push(`<div class="card"><div class="row"><h2>${esc(s.name)}</h2><span class="pill">${s.mode === "live" ? "live" : "paper"} · ${esc(s.profile)}</span></div>
<div class="big">${rs(s.total)}</div><div class="mut">Put in ${rs(s.invested)} · <span class="${ret >= 0 ? "up" : "dn"}">${(ret * 100).toFixed(1)}%</span> · NAV ${s.nav.toFixed(2)} · as of ${esc(s.date)}${s.crash_mode ? " · 🔻 crash rule ON" : ""}</div>
${spark(s.nav_series)}
<div class="row"><span>Today</span><span>${acts ? `${acts} action${acts > 1 ? "s" : ""} · ${ack ? (ack.status === "done" ? "✅ done" : "❌ skipped") : "⏳ pending"}` : "nothing to do"}</span></div>
${acts ? `<a class="btn" href="/b/${encodeURIComponent(m.id)}/${s.date}?k=${env.DASH_KEY}">Open today's orders</a>` : ""}
${sleeves}
${reports(s.reports)}
${s.legacy && Object.keys(s.legacy).length ? `<details><summary>Old holdings (outside the system) · ${Object.keys(s.legacy).length}</summary>${Object.entries(s.legacy).map(([k, q]) => `<div class="row"><span>${esc(k)}</span><span class="mut">× ${q}</span></div>`).join("")}</details>` : ""}
<details><summary>Last message</summary><pre>${esc((s.text || "").replace(/<[^>]+>/g, ""))}</pre></details></div>`);
  }
  if (ms.length > 1) html += `<div class="card"><div class="mut">All accounts</div><div class="big">${rs(fam)}</div></div>`;
  return page("Family portfolio", html + cards.join(""));
}
