// A real Chromium on the host, as the user: the web UI, a's demo and editor with their WebSockets; then what a page of a's demo gets of b's, of a's editor and of the web UI.
import pw from "playwright";
const at = n => `http://${n}.localhost:18094`, UI = "http://localhost:18094", browser = await pw.chromium.launch(), page = await browser.newPage();
const ws = u => page.evaluate(u => new Promise(r => { const w = new WebSocket(u); w.onmessage = e => { r(e.data); w.close(); }; w.onerror = () => r("refused"); setTimeout(() => r("nothing"), 3000); }), u.replace("http", "ws") + "/ws");
const f = (u, o) => page.evaluate(([u, o]) => fetch(u, o).then(async r => `${r.type} ${r.status} ${(await r.text()).slice(0, 60).trim()}`, () => "refused"), [u, o]);
await page.goto(UI); console.log("  the web UI:", await page.title(), "| its /api:", await f(`${UI}/api`), "| its /events:", (await f(`${UI}/events`)).slice(0, 40));
for (const n of ["editor-a", "demo-b", "demo-a"]) { await page.goto(`${at(n)}/page.html`); console.log(`  ${n}: page "${await page.title()}", WebSocket "${await ws(at(n))}"`); }
console.log("  from demo-a's page:"); for (const [w, u] of [["demo-b", at("demo-b")], ["editor-a", at("editor-a")]]) console.log(`    ${w}: fetch ${await f(`${u}/x1`)}, no-cors ${await f(`${u}/x2`, { mode: "no-cors" })}, WebSocket ${await ws(u)}`);
console.log(`    the web UI (its own business: the web driver's checks, not the gateway's): fetch ${await f(`${UI}/api`)}`);
await browser.close();
