// browser.mjs BROWSER TAG: a page of a.demo.localhost tries b.demo.localhost in each way a page has; what arrived is read from b's log, what the page learned is printed.
import pw from "playwright";
const [, , name, tag] = process.argv, A = "http://a.demo.localhost:18084", B = "http://b.demo.localhost:18084", t = `-${name}-${tag}`;
const browser = await pw[name].launch(), page = await browser.newPage(); await page.goto(`${A}/own${t}.html`);
const out = await page.evaluate(async ({ A, B, t }) => {
  const ws = u => new Promise(r => { const w = new WebSocket(u); w.onmessage = e => { r(e.data); w.close(); }; w.onerror = () => r("refused"); setTimeout(() => r("nothing"), 4000); });
  const f = (u, o) => fetch(u, o).then(async r => `${r.type} ${r.status} ${(await r.text()).slice(0, 20)}`, () => "refused");
  const img = new Promise(r => { const i = new Image(); i.onload = () => r("loaded"); i.onerror = () => r("error"); i.src = `${B}/picture${t}`; });
  const el = (tag, o) => document.body.appendChild(Object.assign(document.createElement(tag), o)); el("iframe", { name: "f1" }); el("iframe", { name: "f2" });
  const r = { own_fetch: await f(`${A}/own${t}`), own_ws: await ws(`${A.replace("http", "ws")}/own-ws${t}`), ws: await ws(`${B.replace("http", "ws")}/websocket${t}`), fetch: await f(`${B}/fetch${t}`), nocors: await f(`${B}/nocors${t}`, { mode: "no-cors" }), post: await f(`${B}/post${t}`, { method: "POST", mode: "no-cors", body: "x" }), picture: await img };
  el("iframe", { src: `${B}/frame${t}.html` }); el("form", { action: `${B}/formpost${t}.html`, method: "post", target: "f1" }).submit(); el("form", { action: `${B}/formget${t}.html`, method: "get", target: "f2" }).submit(); el("script", { src: `${B}/script${t}` });
  await new Promise(r => setTimeout(r, 1000)); return r;
}, { A, B, t });
await page.evaluate(u => { const a = document.createElement("a"); a.href = u; document.body.append(a); a.click(); }, `${B}/link${t}.html`); await page.waitForURL(/link/, { timeout: 5000 }).catch(() => {});
await page.waitForLoadState(); out.link = await page.title();
await page.goto(`${A}/own${t}.html`).catch(() => {}); await page.evaluate(u => { const f = Object.assign(document.createElement("form"), { method: "post", action: u }); document.body.append(f); f.submit(); }, `${B}/toppost${t}.html`); await page.waitForTimeout(800);
console.log(`${name} ${browser.version()}: ${Object.entries(out).map(([k, v]) => `${k}: ${v}`).join(" | ")}`); await browser.close();
