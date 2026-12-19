// The browser tabs of the sandbox. Each thing has a tab of its own, found again by its name:
// opened once, brought to the front after that. Closing a session closes every tab of it: told
// on a channel, each of its pages closes itself and the dashboard closes the ones it opened.
import type { Session } from '../api/types';

const channel = new BroadcastChannel('sandbox-tabs');

/** Tells every page that a session is gone. */
export const announceDeleted = (s: Session): void => channel.postMessage(s);

/** Runs `fn` whenever another page says a session is gone. Returns how to stop listening. */
export function onSessionDeleted(fn: (s: Session) => void): () => void {
  const heard = (e: MessageEvent<Session>) => fn(e.data);
  channel.addEventListener('message', heard);
  return () => channel.removeEventListener('message', heard);
}

// The tabs this page opened, by name.
const opened = new Map<string, Window>();

/** Notes a tab this page opened, to close it later. */
export const remember = (name: string, w: Window): void => void opened.set(name, w);

/** The tab of that name, opened if there is none, at the front. Always called inside the click,
 *  before any await, or the popup blocker eats the new tab. */
export function openTab(name: string): Window | null {
  const w = window.open('', name);
  w?.focus();
  if (w) remember(name, w);
  return w;
}

/** Still empty, so ours to fill. Reading another site's tab (GitHub) throws: it is long filled. */
export function isFresh(w: Window): boolean {
  try {
    return w.location.href === 'about:blank';
  } catch {
    return false;
  }
}

export const closeTab = (name: string): void => opened.get(name)?.close();

export const sessionTab = (id: string): string => 'session-' + id;
export const itemTab = (url: string): string => 'item-' + url;

/** A session's panel in a tab of its own (WEB-97): `left` what its project's plugins show (the
 *  changed files), `right` its side chats. */
export type PanelSide = 'left' | 'right';

export const panelTab = (id: string, side: PanelSide): string => `panel-${id}-${side}`;
export const panelAddress = (id: string, side: PanelSide): string => `/panel#${id}/${side}`;

/** Opens the session's panel in its tab, or brings that tab to the front. */
export function openPanel(id: string, side: PanelSide): void {
  const w = openTab(panelTab(id, side));
  if (w && isFresh(w)) w.location.replace(panelAddress(id, side));
}

/** Which panel a /panel address is for: `#<id>/<side>`; null for any other. */
export function panelOf(hash: string): { id: string; side: PanelSide } | null {
  const at = /^#?(.+)\/(left|right)$/.exec(hash);
  return at ? { id: at[1]!, side: at[2] as PanelSide } : null;
}

export const pageTab = (id: string, plugin: string, page: string, arg = ''): string => `page-${id}-${plugin}-${page}-${arg}`;
export const pageAddress = (id: string, plugin: string, page: string, arg = ''): string =>
  `/page#${id}/${plugin}/${page}` + (arg ? '/' + encodeURIComponent(arg) : '');

/** Opens a plugin's page for a session (WEB-283), the control's argument with it: in its tab, one
 *  for each session, page and argument, brought to the front and drawn anew where it is open (WEB-284). */
export function openPage(id: string, plugin: string, page: string, arg = ''): void {
  const w = openTab(pageTab(id, plugin, page, arg));
  if (!w) return;
  const address = pageAddress(id, plugin, page, arg);
  if (isFresh(w) || w.location.pathname + w.location.hash !== address) w.location.replace(address);
  else w.location.reload();
}

/** Which page a /page address is for: `#<id>/<plugin>/<page>[/<argument>]`; null for any other. */
export function pageOf(hash: string): { id: string; plugin: string; page: string; arg: string } | null {
  const [id, plugin, page, ...rest] = hash.replace(/^#/, '').split('/');
  if (!id || !plugin || !page) return null;
  try {
    return { id, plugin, page, arg: decodeURIComponent(rest.join('/')) };
  } catch {
    return null;
  }
}
