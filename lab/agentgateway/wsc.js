// A WebSocket client (Node's own): wsc.js URL SECONDS. Sends a count twice a second, prints each answer with the time, and when and how the connection ended.
const [, , url, secs] = process.argv, t0 = Date.now(), at = () => ((Date.now() - t0) / 1000).toFixed(1);
const ws = new WebSocket(url); let n = 0, got = 0, timer, mine = false;
ws.onopen = () => { console.log(at(), "open"); timer = setInterval(() => ws.send(String(++n)), 500); setTimeout(() => { mine = true; ws.close(); }, secs * 1000); };
ws.onmessage = e => { if (e.data.startsWith("hello")) console.log(at(), e.data); else got++; };
ws.onerror = e => console.log(at(), "error", e.message || "");
ws.onclose = e => { clearInterval(timer); console.log(at(), mine ? "closed by us" : "ENDED by the other side", "code", e.code, `sent ${n} echoed ${got}`); process.exit(0); };
