import { chromium, firefox, webkit } from 'playwright';
import { readFileSync } from 'fs';
const html = readFileSync(new URL('./page.html', import.meta.url), 'utf8');
const wait = ms => new Promise(r => setTimeout(r, ms));
const out = {};
for (const [name, bt] of Object.entries({ chromium, firefox, webkit })) {
  const b = await bt.launch(); const v = b.version();
  for (const mode of ['declarative', 'js']) {
    const pg = await b.newPage();
    const errs = []; pg.on('pageerror', e => errs.push(e.message)); pg.on('dialog', d => { errs.push('DIALOG ' + d.type()); d.dismiss(); });
    await pg.route('**/*', r => r.fulfill({ contentType: 'text/html', body: html }));
    await pg.goto('http://lab.test/' + (mode === 'js' ? '?js=1' : ''));
    const open = id => pg.evaluate(i => document.getElementById(i).matches(':popover-open'), id);
    const rect = s => pg.evaluate(s => { const r = document.querySelector(s).getBoundingClientRect(); return [r.x, r.y, r.width, r.height].map(Math.round).join(','); }, s);
    const r = { support: await pg.evaluate(() => ({ popover: 'popover' in HTMLElement.prototype, hint: (() => { const d = document.createElement('div'); d.popover = 'hint'; return d.popover === 'hint'; })(), interestForElement: 'interestForElement' in HTMLButtonElement.prototype })) };
    // scroll row so c2 sits at its right edge
    await pg.evaluate(() => document.getElementById('row').scrollLeft = 60);
    const before = await rect('#c2'), rowBefore = await rect('#row');
    await pg.mouse.move(0, 300); await pg.hover('#c2'); await wait(1200);
    r.hoverOpens = await open('p2');
    r.noLayoutShift = before === await rect('#c2') && rowBefore === await rect('#row');
    if (r.hoverOpens) {
      const p = await pg.evaluate(() => { const p = document.getElementById('p2').getBoundingClientRect(), row = document.getElementById('row').getBoundingClientRect(); const top = document.elementFromPoint(p.x + p.width / 2, p.y + p.height / 2); return { p: [p.x, p.y, p.width, p.height].map(Math.round), rowBottom: Math.round(row.bottom), rowRight: Math.round(row.right), onTop: top?.id === 'p2' }; });
      r.popoverRect = p.p; r.notClipped = p.onTop && p.p[2] >= 260 && p.p[1] + p.p[3] > p.rowBottom; r.extendsPastRow = p.p[0] + p.p[2] > p.rowRight;
    }
    await pg.mouse.move(0, 300); await wait(1200);
    r.leaveCloses = !(await open('p2'));
    await pg.focus('#far'); await pg.keyboard.press('Shift+Tab'); await wait(1200);
    r.focusTarget = await pg.evaluate(() => document.activeElement.id);
    r.focusOpens = await open('p3');
    await pg.keyboard.press('Tab'); await wait(1200);
    r.blurCloses = !(await open('p3'));
    r.errors = errs;
    out[`${name} ${v} ${mode}`] = r; await pg.close();
  }
  await b.close();
}
console.log(JSON.stringify(out, null, 1));
