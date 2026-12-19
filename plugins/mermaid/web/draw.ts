// Draws a diagram with Mermaid (this web part's own dependency, MMD-15, loaded only when a diagram
// is drawn), safely: a diagram is the agent's text, whatever a prompt injection put into it, drawn
// on the web UI's own origin (SECURITY.md › Plugins › mermaid).
//
// SEC-83: Mermaid's strict security level (no click handler, no script), labels drawn as SVG text
// (and a quoted label's < and > as entity codes), so any HTML in them shows as text, and no diagram
// may change that (its directives' and front
// matter's config keys in `secure`). What Mermaid drew is then gone through once more before it is
// shown: no element that runs or loads anything, no link (its text kept), no event handler.
// SEC-84: nothing is loaded from elsewhere: a style's url(…) and an image shape's address are taken
// out of the source before Mermaid sees it, and out of what it drew.

/** The config keys a diagram may not set (its `%%{init}%%` or its front matter's `config`). */
export const SECURE = ['secure', 'securityLevel', 'startOnLoad', 'maxTextSize', 'maxEdges', 'suppressErrorRendering',
  'htmlLabels', 'flowchart', 'theme', 'themeCSS', 'themeVariables', 'darkMode', 'fontFamily', 'altFontFamily',
  'dompurifyConfig', 'elk', 'look', 'handDrawnSeed', 'layout', 'markdownAutoWrap', 'icons'];

const URL_IN_CSS = /url\s*\(\s*(?!['"]?#)[^)]*\)/gi;
const IMPORT = /@import[^;]*;?/gi;

/** The diagram's source, with nothing in it that loads from an address: no url(…) in its styles,
 *  no image shape's image (`@{ img: … }`); and its quoted texts' `<` and `>` as Mermaid's entity
 *  codes, which it shows as those characters, so that HTML in a label is shown as it was written. */
export function safeSource(source: string): string {
  return source
    .replace(/"[^"\n]*"/g, quoted => quoted.replaceAll('<', '#lt;').replaceAll('>', '#gt;'))
    .split('\n')
    .map(line => /^\s*(style|classDef|linkStyle|class)\b/i.test(line) ? line.replace(URL_IN_CSS, 'none') : line)
    .join('\n')
    .replace(/(@\{[^}]*?\bimg\s*:\s*)("[^"]*"|'[^']*'|[^,}\s]+)/g, '$1""');
}

const DROP = new Set(['script', 'iframe', 'frame', 'object', 'embed', 'img', 'image', 'picture', 'video', 'audio', 'source',
  'track', 'link', 'meta', 'base', 'form', 'input', 'button', 'textarea', 'select', 'animate', 'animatemotion',
  'animatetransform', 'set', 'discard', 'handler', 'listener', 'feimage']);
const ADDRESSES = new Set(['href', 'xlink:href', 'src', 'srcset', 'action', 'formaction', 'background', 'poster', 'data', 'ping']);

/** What Mermaid drew, as elements of this page's, with nothing in them that runs, follows or loads
 *  anything: parsed where nothing runs or loads (DOMParser's document), gone through, then taken
 *  into the page. Its styles (scoped to its id by Mermaid) come apart from the drawing, so that the
 *  drawing holds only what it shows. Null where it holds no SVG. */
export function cleanSvg(svg: string): { svg: SVGSVGElement; styles: HTMLStyleElement[] } | null {
  const doc = new DOMParser().parseFromString(`<!doctype html><body>${svg}`, 'text/html');
  const root = doc.querySelector('svg');
  if (!root) return null;
  for (const el of [root, ...root.querySelectorAll('*')]) {
    const tag = el.localName.toLowerCase();
    if (DROP.has(tag)) {
      el.remove();
      continue;
    }
    for (const { name, value } of [...el.attributes]) {
      const n = name.toLowerCase();
      if (n.startsWith('on') || (ADDRESSES.has(n) && !value.trim().startsWith('#'))) el.removeAttribute(name);
      else if (n === 'style' || n === 'fill' || n === 'stroke' || n === 'filter' || n === 'mask' || n === 'clip-path'
        || n.startsWith('marker')) {
        const safe = value.replace(URL_IN_CSS, 'none').replace(IMPORT, '');
        if (safe !== value) el.setAttribute(name, safe);
      }
    }
    if (tag === 'style') el.textContent = (el.textContent ?? '').replace(IMPORT, '').replace(URL_IN_CSS, 'none');
    if (tag === 'a') el.replaceWith(...el.childNodes);  // its text stays; it leads nowhere
  }
  const styles = [...root.querySelectorAll('style')].map(s => {
    s.remove();
    const style = document.createElement('style');
    style.textContent = s.textContent;
    return style;
  });
  return { svg: document.importNode(root, true) as unknown as SVGSVGElement, styles };
}

/** Whether the pages show the dark theme: pinned to night, or following a browser set to dark (WEB-98, WEB-137). */
export function isDark(): boolean {
  const pinned = document.documentElement.dataset.theme;
  return pinned ? pinned === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
}

let drawn = 0;

/** What draw needs of Mermaid. */
type Mermaid = Pick<typeof import('mermaid').default, 'initialize' | 'parse' | 'render'>;

/** The diagram drawn, in the pages' theme: its SVG, or Mermaid's error where it cannot parse or draw
 *  it (MMD-13). Mermaid is loaded (`load`) on the first draw. */
export async function draw(source: string, dark: boolean, load: () => Promise<{ default: Mermaid }> = () => import('mermaid'))
  : Promise<{ svg: SVGSVGElement; styles: HTMLStyleElement[] } | { error: string }> {
  try {
    const { default: mermaid } = await load();
    mermaid.initialize({
      startOnLoad: false, securityLevel: 'strict', theme: dark ? 'dark' : 'default', darkMode: dark,
      htmlLabels: false, flowchart: { htmlLabels: false }, suppressErrorRendering: true, maxTextSize: 50_000, secure: SECURE,
    });
    const text = safeSource(source);
    await mermaid.parse(text);
    const { svg } = await mermaid.render(`mermaid-plugin-${++drawn}`, text);
    const clean = cleanSvg(svg);
    return clean ?? { error: 'Mermaid drew nothing.' };
  } catch (e) {
    return { error: e instanceof Error ? e.message : String(e) };
  }
}
