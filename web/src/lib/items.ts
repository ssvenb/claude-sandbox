// What a project's plugins list, and which of it belongs to a run's session.
import type { Item, ItemList, ProjectInfo, Session } from '../api/types';

/** An item's tooltip: its ref, note and title, then what its status mark means, and why it cannot be opened. */
export const tip = (i: Item): string =>
  [(i.ref ? i.ref + ' ' : '') + (i.note ? i.note + ': ' : '') + i.title, i.status_text, i.unavailable && `Unavailable: ${i.unavailable}`]
    .filter(Boolean)
    .join('\n');

/** What an item's link is keyed by: its address, so that it stays the same link when others come before it, and a click on it opens
 *  no other; one that cannot be opened has none (WEB-331), so whose it is. */
export const keyOf = (i: Item): string => i.url || `${i.run_id}-${i.port}`;

const LOOPBACK = /^(localhost|127(\.\d+){3}|\[::1\])$/;

/** What a plugin publishes for a running session (its servers' ports) links from wherever this
 *  page was opened: `{host}` in its url is this page's own host name, `{hostport}` that with its port.
 *  Its demo is a name under localhost where the page was opened on this machine (WEB-332), whether or
 *  not it has a port of its own. */
export const here = (i: Item): Item => i.demo && LOOPBACK.test(location.hostname)
  ? { ...i, url: `http://${i.run_id}-${i.port}.localhost${location.port && ':' + location.port}/`, unavailable: null }
  : { ...i, url: i.url.replaceAll('{hostport}', location.host).replaceAll('{host}', location.hostname) };

/** The items a session carries itself, while it runs. */
export const liveItems = (s: Session): Item[] => (s.items ?? []).map(here);

/** Its demo (dev-server's, marked `demo`: DEV-74), which the dashboard shows on its branch's heading
 *  (WEB-229); and the rest of what it carries, which stays on its window. */
export const demoItems = (s: Session): Item[] => liveItems(s).filter(i => i.demo);
export const otherLiveItems = (s: Session): Item[] => liveItems(s).filter(i => !i.demo);

/** What plugins list of a run: the pull requests on the branch it works on, as its run's record
 *  keeps it (SET-82: no plugin ties an item to a run, PLG-67), then the items they put on its session
 *  (naming the run). Each once. */
export function runItems(said: ProjectInfo, runId: string | null | undefined, branch: string | null | undefined): Item[] {
  const own = (said.session_items ?? []).filter(i => !!runId && i.run_id === runId);
  const on = [...said.lists.flatMap(list => list.items), ...(said.run_items ?? [])].filter(i => !!branch && i.branch === branch);
  const all = [...on, ...own];
  return all.filter((i, at) => all.findIndex(o => o.url === i.url) === at);
}

/** Lists a plugin made, and a section for each run item that names one (an open pull request, of
 *  a run or opened by hand: WEB-162). */
export function sections(said: ProjectInfo): ItemList[] {
  const lists = said.lists.map(list => ({ title: list.title, items: [...list.items] }));
  for (const i of said.run_items ?? []) {
    if (!i.section) continue;
    let list = lists.find(l => l.title === i.section);
    if (!list) lists.push((list = { title: i.section, items: [] }));
    list.items.push(i);
  }
  return lists;
}

/** A project's open pull requests whose branch a new session can be started on: what its plugins
 *  listed with a `branch`, merged ones left out. */
export function openPulls(said: ProjectInfo | undefined): Item[] {
  if (!said) return [];
  const all = [...said.lists.flatMap(list => list.items), ...(said.run_items ?? [])];
  return all.filter((i, at) => i.branch && i.status !== 'done' && all.findIndex(o => o.url === i.url) === at);
}
