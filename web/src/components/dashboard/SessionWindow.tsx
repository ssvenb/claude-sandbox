import { useId, type MouseEvent, type ReactNode } from 'react';
import type { Item, RoleInfo, Session } from '../../api/types';
import { tip } from '../../lib/items';
import { isGroupRun, projectName, resumeOf, roleName, SAYS, titled } from '../../lib/session';
import { useHoverCard } from '../../hooks/useHoverCard';
import { BusyButton } from '../common/BusyButton';
import { Chip } from '../common/Chip';
import { Icon, isIcon, type IconName } from '../common/Icon';
import { useDashboardActions } from './DashboardContext';

/** An item on a session's row: opens in its own tab, which closes with the session. */
export function SessionChips({ session, items }: { session: Session; items: Item[] }) {
  const { openItem } = useDashboardActions();
  return <>{items.map((i, k) => <Chip key={k} item={i} onClick={e => openItem(e, i, session)} />)}</>;
}

/** What a running session is at right now: the messages waiting for its sandbox, the tool it
 *  runs, else what it last said. */
export function doing(s: Session): { text: string; tool: boolean } {
  const tool = s.status === 'working' && !!s.activity;
  const text = s.status === 'starting' ? (s.waiting ? `${s.waiting} message${s.waiting > 1 ? 's' : ''} waiting` : '')
    : tool ? s.activity!
    : (s.said ?? '').replace(/[#*`>|]/g, '').replace(/\s+/g, ' ').trim().slice(0, 1000);
  return { text, tool };
}

/** An icon badge on a window (WEB-313): its name (its aria-label, and its line in the hover card),
 *  what it draws, a count, and the item it opens, if it opens one. */
export interface Badge {
  kind: 'role' | 'parent' | 'pr' | 'server' | 'link';
  label: string;
  icon?: IconName;
  /** A server's lamp in place of an icon: lit once it answers. */
  lamp?: 'up' | 'starting';
  count?: number;
  /** A pull request's CI, or the worst of theirs. */
  tone?: string;
  item?: Item;
  /** More about it, shown under its name in the hover card only. */
  more?: string;
}

const WORST = ['fail', 'pending', 'ok', 'done'];
const named = (i: Item) => tip(i).split('\n').join(', ');
/** A pull request: an item its plugin refers to by number (`#12`). */
const isPull = (i: Item) => /^#\d+$/.test(i.ref ?? '');

/** A window's badges: its role, the orchestrator that started it, its pull requests (one badge, with
 *  their count, opening the open one), its servers' lamps and the rest of its items (its VM, VM-72) by their icons. */
export function badgesOf(items: Item[], role?: RoleInfo | null, by?: string): Badge[] {
  const out: Badge[] = [];
  if (role) out.push({ kind: 'role', label: `Role: ${roleName(role)}`, icon: 'person', more: role.description ?? undefined });
  if (by) out.push({ kind: 'parent', label: by, icon: 'hub' });
  const prs = items.filter(isPull);
  if (prs.length) {
    const tone = WORST.find(w => prs.some(i => i.status === w));
    const label = prs.length === 1 ? `Pull request ${named(prs[0]!)}` : `${prs.length} pull requests: ${prs.map(named).join('; ')}`;
    out.push({ kind: 'pr', label, icon: 'pr', count: prs.length, tone, item: prs.find(i => i.status !== 'done') ?? prs[0] });
  }
  for (const i of items) {
    if (isPull(i)) continue;
    if (i.port !== undefined) out.push({ kind: 'server', label: `Server ${i.ref || i.title}, ${i.up ? 'up' : 'starting'}`, lamp: i.up ? 'up' : 'starting', item: i });
    else if (isIcon(i.icon)) out.push({ kind: 'link', label: [i.title || i.ref, i.status_text].filter(Boolean).join(', '), icon: i.icon, item: i });
    else out.push({ kind: 'link', label: named(i), icon: 'open', item: i });
  }
  return out;
}

function Drawn({ b }: { b: Badge }): ReactNode {
  return b.lamp ? <span className={'lamp live' + (b.lamp === 'up' ? ' up' : '')} /> : b.icon ? <Icon name={b.icon} /> : null;
}

interface Props {
  session: Session;
  /** Its pull requests and the servers it publishes but its demo (that is on its branch's heading, WEB-229). */
  items: Item[];
  /** The role it runs as, if any. */
  role?: RoleInfo | null;
  /** Which orchestrator started it, in words, if one did. */
  startedBy?: string;
}

/** A running session as a window, compact (WEB-312): a status dot in the colour of how it is doing
 *  (spelled out only for a screen reader), its title and the buttons that stop and delete it; what it
 *  is at, on one muted line; a project group's run's `project · branch`; and a row of icon badges
 *  (WEB-313). Each line cut off with an ellipsis (WEB-310), all windows of one height (WEB-309). The
 *  rest, and each line whole, is in its hover card (WEB-314, WEB-315). An ended one (an orchestrator's,
 *  WEB-168) is greyed out, with a Resume button in place of the stop button where its run's record
 *  keeps its own branch name (SET-81). A click anywhere on it but its buttons and the badges that open
 *  something opens its session (WEB-311). */
export function SessionWindow({ session: s, items, role, startedBy }: Props) {
  const { show, stop, remove, start, openItem } = useDashboardActions();
  const hover = useHoverCard<HTMLElement, HTMLDivElement>();
  const cardId = useId();
  // A project group's run started on a project (ORC-231): that project, and the branch it works on (WEB-308).
  const on = isGroupRun(s) && s.project ? [projectName(s.project), s.branch].filter(Boolean).join(' · ') : '';
  const ended = s.exit !== null;
  const says = ended ? 'ended' : s.status ? SAYS[s.status] : '';
  const now = doing(s);
  const state = ended ? 'ended' : s.status ?? '';
  const badges = badgesOf(items, role, startedBy || (s.parent ? `Started by orchestrator ${s.parent}` : ''));
  // Its title button opens it from the keyboard; the window itself takes the pointer's clicks.
  const open = (e: MouseEvent) => { if (!(e.target as Element).closest('button, a')) show(s); };
  return (
    <>
      <article ref={hover.anchor} className={('window ' + state).trim()} aria-label={`${titled(s)}: ${says}`}
        aria-describedby={cardId} onClick={open} {...hover.anchorProps}>
        <span className={'dot lamp ' + state} />
        <button className="open" onClick={() => show(s)}>{titled(s)}</button>
        <div className="acts">
          {!ended
            ? <BusyButton className="icon stop" onClick={() => stop(s)} aria-label="Stop session" title="Stop"><Icon name="stop" /></BusyButton>
            : !!s.run_id && !!s.resumable && <BusyButton className="icon play" onClick={() => start(resumeOf(s))} aria-label="Resume session" title="Resume"><Icon name="play" /></BusyButton>}
          <BusyButton className="icon" onClick={() => remove(s)} aria-label="Delete session" title="Delete"><Icon name="trash" /></BusyButton>
        </div>
        <div className={now.tool ? 'doing tool' : 'doing'}>{now.text}</div>
        {on && <div className="branch mono">{on}</div>}
        <div className="badges">
          {badges.map((b, k) => {
            const cls = ['badge', b.kind, b.tone].filter(Boolean).join(' ');
            const inner = <><Drawn b={b} />{b.count ? <b>{b.count}</b> : null}</>;
            const item = b.item;
            return item
              ? <a key={k} className={cls} href={item.url} target="_blank" rel="noopener" aria-label={b.label} onClick={e => openItem(e, item, s)}>{inner}</a>
              : <span key={k} className={cls} aria-label={b.label}>{inner}</span>;
          })}
        </div>
      </article>
      <div ref={hover.card} id={cardId} popover="hint" role="tooltip" className={('hovercard ' + state).trim()}
        data-open={hover.open || undefined} {...hover.cardProps}>
        <p className="says"><span className={'dot lamp ' + state} />{says.charAt(0).toUpperCase() + says.slice(1)}</p>
        <p className="title">{titled(s)}</p>
        {now.text && <p className={now.tool ? 'doing tool' : 'doing'}>{now.text}</p>}
        {on && <p className="branch mono">{on}</p>}
        {!!badges.length && (
          <ul>
            {badges.map((b, k) => (
              <li key={k} className={[b.kind, b.tone].filter(Boolean).join(' ')}><Drawn b={b} /><span>{b.label}{b.more && <small>{b.more}</small>}</span></li>
            ))}
          </ul>
        )}
      </div>
    </>
  );
}
