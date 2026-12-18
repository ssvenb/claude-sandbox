import { act, fireEvent, render, renderHook, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ToolCall } from '@ui/plugins';
import { DiagramPage } from '../../web/DiagramPage';
import { diagramsIn, newest } from '../../web/diagrams';
import { cleanSvg, draw, isDark, safeSource, SECURE } from '../../web/draw';
import ui from '../../web/index';
import { session } from '../../../../web/tests/unit/fixtures';

const block = (source: string, title?: string) =>
  `<<<mermaid-plugin diagram ${JSON.stringify(title === undefined ? {} : { title })}>>>\n${source}\n<<<end of mermaid-plugin diagram>>>\n`
  + "The diagram is shown in the session's chat: its Diagram button opens it, drawn.";
const call = (output: string, id = 't'): ToolCall => ({ id, name: 'Bash', output, error: false, done: true });

vi.mock('../../web/draw', async real => ({ ...(await real<typeof import('../../web/draw')>()), draw: vi.fn() }));
const drawMock = vi.mocked(draw);
const { draw: realDraw } = await vi.importActual<typeof import('../../web/draw')>('../../web/draw');

describe('the diagrams in the tool calls (MMD-08)', () => {
  it("finds show-mermaid's blocks in an output, with their titles", () => {
    expect(diagramsIn(block('graph LR\n  A --> B', 'Flow') + '\n' + block('graph TD\n  C --> D'))).toEqual([
      { source: 'graph LR\n  A --> B', title: 'Flow' },
      { source: 'graph TD\n  C --> D', title: null },
    ]);
    expect(diagramsIn(block('graph LR', 'Flow').replaceAll('\n', '\r\n'))).toEqual([{ source: 'graph LR', title: 'Flow' }]);
    expect(diagramsIn('nothing here')).toEqual([]);
    expect(diagramsIn('<<<mermaid-plugin diagram {nope}>>>\ngraph\n<<<end of mermaid-plugin diagram>>>')).toEqual([]);
  });

  it("takes the newest as the last block in the conversation's order, whatever tool ran it", () => {
    const tools = [call(block('graph LR\n  A', 'One'), 'a'), { ...call(block('graph LR\n  B', 'Two'), 'b'), name: 'shell' }, call('ls output', 'c')];
    expect(newest(tools)).toEqual({ source: 'graph LR\n  B', title: 'Two' });
    expect(newest([call('a'), call('b')])).toBeNull();
    expect(newest([])).toBeNull();
  });
});

describe('drawing safely (SEC-83, SEC-84)', () => {
  it("writes a quoted text's < and > as Mermaid's entity codes, and leaves the rest of the syntax as it was", () => {
    expect(safeSource('graph LR\n  A["<b>x</b>"] --> B<-->C')).toBe('graph LR\n  A["#lt;b#gt;x#lt;/b#gt;"] --> B<-->C');
  });

  it("takes every url(…) out of the styles, and an image shape's image", () => {
    expect(safeSource('graph LR\n  classDef far fill:url(http://x/f.svg),stroke:#f00\n  style A fill:URL( "https://e.org/x.svg" )'))
      .toBe('graph LR\n  classDef far fill:none,stroke:#f00\n  style A fill:none');
    expect(safeSource('graph LR\n  A@{ img: "https://e.org/i.png", h: 60 }')).toBe('graph LR\n  A@{ img: "", h: 60 }');
    expect(safeSource('graph LR\n  A[url(x)]')).toBe('graph LR\n  A[url(x)]');  // a label's text stays
  });

  it('keeps nothing of what was drawn that runs, follows a link or loads, and its styles apart', () => {
    const drawn = cleanSvg(`<svg id="m" xmlns="http://www.w3.org/2000/svg"><style>@import url(http://x/a.css); #m .a{fill:url(https://e.org/f.svg)} #m .b{fill:url(#grad)}</style>
      <script>alert(1)</script><g onclick="alert(2)" style="fill:url(http://x/y)"><a href="https://example.org" xlink:href="javascript:x()"><text>link</text></a>
      <image href="http://x/i.png"/><use href="#ok"/><use href="http://x/s.svg#a"/><foreignObject><img src="x" onerror="alert(3)"><span>t</span></foreignObject></g></svg>`)!;
    const svg = drawn.svg;
    expect(svg.ownerDocument).toBe(document);
    expect(svg.querySelector('script, a, image, img')).toBeNull();
    expect(svg.querySelector('style')).toBeNull();
    expect(svg.textContent).toContain('link');
    const g = svg.querySelector('g')!;
    expect(g.getAttribute('onclick')).toBeNull();
    expect(g.getAttribute('style')).toBe('fill:none');
    expect([...svg.querySelectorAll('use')].map(u => u.getAttribute('href'))).toEqual(['#ok', null]);
    expect(svg.querySelector('span')!.textContent).toBe('t');
    expect(drawn.styles.map(s => s.textContent!.trim())).toEqual(['#m .a{fill:none} #m .b{fill:url(#grad)}']);
    expect(cleanSvg('<p>no svg</p>')).toBeNull();
  });

  it('draws in Mermaid\'s strict mode, labels as text, the diagram unable to change that, in the theme asked for', async () => {
    const mermaid = { initialize: vi.fn(), parse: vi.fn(async () => ({})), render: vi.fn(async () => ({ svg: '<svg id="d"><text>A</text></svg>' })) };
    const done = await realDraw('graph LR\n  A["<b>"]', true, async () => ({ default: mermaid as never }));
    expect(mermaid.initialize).toHaveBeenCalledWith(expect.objectContaining({
      securityLevel: 'strict', theme: 'dark', htmlLabels: false, flowchart: { htmlLabels: false }, startOnLoad: false, secure: SECURE }));
    expect(SECURE).toEqual(expect.arrayContaining(['securityLevel', 'htmlLabels', 'flowchart', 'theme', 'themeCSS', 'themeVariables', 'secure']));
    expect(mermaid.render).toHaveBeenCalledWith(expect.any(String), 'graph LR\n  A["#lt;b#gt;"]');
    expect('svg' in done && done.svg.textContent).toBe('A');
    await realDraw('graph LR', false, async () => ({ default: mermaid as never }));
    expect(mermaid.initialize).toHaveBeenLastCalledWith(expect.objectContaining({ theme: 'default' }));
  });

  it("gives Mermaid's error where it cannot parse the diagram (MMD-13)", async () => {
    const mermaid = { initialize: vi.fn(), parse: vi.fn(async () => { throw new Error('Parse error on line 2: Expecting NODE'); }), render: vi.fn() };
    expect(await realDraw('graph LR\n  (((', false, async () => ({ default: mermaid as never }))).toEqual({ error: 'Parse error on line 2: Expecting NODE' });
    expect(mermaid.render).not.toHaveBeenCalled();
  });

  it("follows the pages' theme: the switch's pin, else the browser's setting (MMD-12)", () => {
    const media = (dark: boolean) => vi.stubGlobal('matchMedia', () => ({ matches: dark, addEventListener() {}, removeEventListener() {} }));
    media(true);
    expect(isDark()).toBe(true);
    document.documentElement.dataset.theme = 'light';
    expect(isDark()).toBe(false);
    media(false);
    document.documentElement.dataset.theme = 'dark';
    expect(isDark()).toBe(true);
    delete document.documentElement.dataset.theme;
    expect(isDark()).toBe(false);
    vi.unstubAllGlobals();
  });
});

describe("the chat's Diagram button (MMD-09, MMD-10)", () => {
  afterEach(() => vi.restoreAllMocks());
  const chat = (tools: ToolCall[], s = session({ id: 'ab12' })) => renderHook(() => ui.useChat!(s, tools)).result.current;

  it('is there only while the tool calls hold a diagram, its tooltip the newest one\'s title', () => {
    expect(chat([call('ls')])).toEqual({});
    expect(chat([call(block('graph LR', 'Flow'))], null as never)).toEqual({});
    render(<>{chat([call(block('graph LR', 'One')), call(block('graph TD', 'Two'))]).actions}</>);
    expect(screen.getByRole('button', { name: 'Diagram' }).title).toBe('Diagram: Two');
  });

  it("opens the plugin's page diagram for the session in its tab", () => {
    const w = { focus: vi.fn(), location: { href: 'about:blank', replace: vi.fn() } };
    const open = vi.spyOn(window, 'open').mockReturnValue(w as unknown as Window);
    render(<>{chat([call(block('graph LR'))]).actions}</>);
    expect(screen.getByRole('button', { name: 'Diagram' }).title).toBe('Diagram');
    fireEvent.click(screen.getByRole('button', { name: 'Diagram' }));
    expect(open).toHaveBeenCalledWith('', 'page-ab12-mermaid-diagram-');
    expect(w.location.replace).toHaveBeenCalledWith('/page#ab12/mermaid/diagram');
    expect(ui.pages?.diagram).toBe(DiagramPage);
  });
});

describe('the diagram page (MMD-10..MMD-14)', () => {
  afterEach(() => drawMock.mockReset());
  const page = (tools: ToolCall[], setTitle = vi.fn()) =>
    render(<DiagramPage session={session()} arg="" tools={tools} setTitle={setTitle} />);

  it('says the session has shown no diagram yet, the tab titled Diagram (MMD-14)', () => {
    const setTitle = vi.fn();
    page([call('ls')], setTitle);
    expect(screen.getByText(/has shown no diagram yet/)).toBeTruthy();
    expect(setTitle).toHaveBeenCalledWith('Diagram');
    expect(drawMock).not.toHaveBeenCalled();
  });

  it('draws the newest diagram, titled with its title, and a newer one as it comes (MMD-10, MMD-11)', async () => {
    drawMock.mockImplementation(async source => {
      const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      svg.textContent = source;
      return { svg, styles: [document.createElement('style')] };
    });
    const setTitle = vi.fn();
    const el = page([call(block('graph LR\n  A', 'One'))], setTitle);
    await vi.waitFor(() => expect(el.container.querySelector('svg')!.textContent).toBe('graph LR\n  A'));
    expect(setTitle).toHaveBeenLastCalledWith('One');
    expect(el.container.querySelector('.drawing > style')).toBeTruthy();
    el.rerender(<DiagramPage session={session()} arg="" tools={[call(block('graph LR\n  A', 'One')), call(block('graph TD\n  B', 'Two'))]} setTitle={setTitle} />);
    await vi.waitFor(() => expect(el.container.querySelector('svg')!.textContent).toBe('graph TD\n  B'));
    expect(setTitle).toHaveBeenLastCalledWith('Two');
  });

  it("shows Mermaid's error and the diagram's source as text in place of a drawing (MMD-13)", async () => {
    drawMock.mockResolvedValue({ error: 'Parse error on line 2' });
    const el = page([call(block('graph LR\n  (((', 'Broken'))]);
    await vi.waitFor(() => expect(screen.getByRole('alert').textContent).toContain('Parse error on line 2'));
    expect(screen.getByRole('alert').textContent).toContain('graph LR\n  (((');
    expect(el.container.querySelector('svg')).toBeNull();
  });

  it("draws it anew when the pages' theme changes (MMD-12)", async () => {
    drawMock.mockResolvedValue({ error: 'x' });
    page([call(block('graph LR'))]);
    await vi.waitFor(() => expect(drawMock).toHaveBeenCalledWith('graph LR', false));
    await act(async () => {
      document.documentElement.dataset.theme = 'dark';
      document.dispatchEvent(new Event('themechange'));
    });
    await vi.waitFor(() => expect(drawMock).toHaveBeenLastCalledWith('graph LR', true));
    delete document.documentElement.dataset.theme;
  });
});
