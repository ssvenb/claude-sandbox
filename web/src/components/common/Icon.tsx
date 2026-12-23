// Icons are drawn, so they keep the colour of the button they are on.
import type { ReactNode } from 'react';

const stroke = (d: string, width = 2): ReactNode => (
  <path d={d} fill="none" stroke="currentColor" strokeWidth={width} strokeLinecap="round" strokeLinejoin="round" />
);

const GEAR = 'M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z';

const ICONS = {
  plus: { body: stroke('M10 4v12M4 10h12', 2.2) },
  trash: { body: stroke('M3.5 5.5h13M8 5.5V3.5h4v2M5.5 5.5l.8 11h7.4l.8-11M8.5 8.5v5M11.5 8.5v5') },
  play: { body: <path d="M6 4.2v11.6a.8.8 0 0 0 1.2.7l9.3-5.8a.8.8 0 0 0 0-1.4L7.2 3.5a.8.8 0 0 0-1.2.7z" fill="currentColor" /> },
  stop: { body: <rect x="4.5" y="4.5" width="11" height="11" rx="2" fill="currentColor" /> },
  gear: {
    viewBox: '0 0 24 24',
    body: (
      <g fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <circle cx="12" cy="12" r="3" />
        <path d={GEAR} />
      </g>
    ),
  },
  // A branch to go on working on: a git fork, a line leaving the trunk.
  branch: { body: <g fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round"><circle cx="6" cy="4.5" r="1.8" /><circle cx="6" cy="15.5" r="1.8" /><circle cx="14" cy="6.5" r="1.8" /><path d="M6 6.3v7.4M14 8.3c0 4-8 2.6-8 5.4" /></g> },
  // A role: who an agent is.
  person: { body: stroke('M10 10a3.2 3.2 0 1 0 0-6.4 3.2 3.2 0 0 0 0 6.4zM3.8 17a6.2 6.2 0 0 1 12.4 0', 1.8) },
  // The projects, kept in folders by group.
  folder: { body: stroke('M3 6a1.5 1.5 0 0 1 1.5-1.5h3.5l1.5 2h6A1.5 1.5 0 0 1 17 8v6.5a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 3 14.5z', 1.8) },
  // An agent: a robot's head.
  bot: { body: stroke('M5.5 7h9A1.5 1.5 0 0 1 16 8.5v6a1.5 1.5 0 0 1-1.5 1.5h-9A1.5 1.5 0 0 1 4 14.5v-6A1.5 1.5 0 0 1 5.5 7zM10 7V4M8 11v1M12 11v1', 1.8) },
  // A pull request: a branch's line coming back into the trunk.
  pr: { body: <g fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round"><circle cx="5.5" cy="4.5" r="1.8" /><circle cx="5.5" cy="15.5" r="1.8" /><circle cx="14.5" cy="15.5" r="1.8" /><path d="M5.5 6.3v7.4M14.5 13.7V8a2.5 2.5 0 0 0-2.5-2.5H9.5M11 3.8 9.3 5.5 11 7.2" /></g> },
  // An orchestrator: one node that the others hang from.
  hub: { body: <g fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round"><circle cx="10" cy="4.5" r="2" /><circle cx="4.5" cy="15.5" r="1.8" /><circle cx="10" cy="15.5" r="1.8" /><circle cx="15.5" cy="15.5" r="1.8" /><path d="M10 6.5v7.2M8.8 6.2l-3.5 7.6M11.2 6.2l3.5 7.6" /></g> },
  // A machine of its own (a sandbox's VM): a server, two units high.
  vm: { body: stroke('M4.5 3.5h11A1.5 1.5 0 0 1 17 5v3a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 3 8V5a1.5 1.5 0 0 1 1.5-1.5zM4.5 10.5h11A1.5 1.5 0 0 1 17 12v3a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 3 15v-3a1.5 1.5 0 0 1 1.5-1.5zM6.5 6.5h.01M6.5 13.5h.01', 1.8) },
  // About it: an i in a ring (a window's details, WEB-322).
  info: { body: <>{stroke('M10 9.2v4.8M10 6.3v.01', 2)}<circle cx="10" cy="10" r="7.2" fill="none" stroke="currentColor" strokeWidth="1.8" /></> },
  more: { body: <g fill="currentColor"><circle cx="4.5" cy="10" r="1.6" /><circle cx="10" cy="10" r="1.6" /><circle cx="15.5" cy="10" r="1.6" /></g> },
  sync: { body: stroke('M16 10a6 6 0 0 1-10.6 3.9M4 10a6 6 0 0 1 10.6-3.9M15 2.5v3.8h-3.8M5 17.5v-3.8h3.8', 1.8) },
  clip: { body: stroke('M15.5 9.5 9.6 15.4a3.5 3.5 0 0 1-5-5l6.4-6.4a2.3 2.3 0 0 1 3.3 3.3L7.9 13.7a1.2 1.2 0 0 1-1.7-1.7L12 6.2', 1.8) },
  send: { body: stroke('M10 16V4M4.5 9.5 10 4l5.5 5.5', 2.2) },
  // Down into a tray: what goes on below, out of the way.
  tray: { body: stroke('M10 3.5v7.5M6.5 7.5 10 11l3.5-3.5M3.5 12.5v2a2 2 0 0 0 2 2h9a2 2 0 0 0 2-2v-2', 1.8) },
  retry: { body: stroke('M4 10a6 6 0 1 0 1.8-4.3M4 3.5v3.2h3.2', 1.9) },
  edit: { body: stroke('M12.5 4.5l3 3L8 15H5v-3l7.5-7.5z', 1.8) },
  alert: { body: <><circle cx="10" cy="10" r="7.5" fill="currentColor" /><path d="M10 6v4.6M10 13.6v.01" stroke="var(--panel, #fff)" strokeWidth="2" strokeLinecap="round" /></> },
  key: { body: <>{stroke('M9.6 10.4 16 4M13.6 6.4l2 2M11.6 8.4l1.6 1.6', 1.8)}<circle cx="6.8" cy="13.2" r="3.3" fill="none" stroke="currentColor" strokeWidth="1.8" /></> },
  upload: { body: stroke('M10 12.5V3.5M6.5 7 10 3.5 13.5 7M3.5 12v2.5a2 2 0 0 0 2 2h9a2 2 0 0 0 2-2V12', 1.8) },
  check: { body: stroke('M4.5 10.5 8 14l7.5-8', 2.4) },
  close: { body: stroke('M5 5l10 10M15 5 5 15', 2.2) },
  // A window with one of its sides set off: the panel there.
  panelLeft: { body: <>{stroke('M4.5 3.5h11a1.5 1.5 0 0 1 1.5 1.5v10a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 3 15V5a1.5 1.5 0 0 1 1.5-1.5zM7.5 3.5v13', 1.8)}</> },
  panelRight: { body: <>{stroke('M4.5 3.5h11a1.5 1.5 0 0 1 1.5 1.5v10a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 3 15V5a1.5 1.5 0 0 1 1.5-1.5zM12.5 3.5v13', 1.8)}</> },
  aside: { body: stroke('M4.5 4h11A1.5 1.5 0 0 1 17 5.5v7a1.5 1.5 0 0 1-1.5 1.5H9.5l-4 3v-3h-1A1.5 1.5 0 0 1 3 12.5v-7A1.5 1.5 0 0 1 4.5 4z', 1.8) },
  back: { body: stroke('M11.5 4.5 6 10l5.5 5.5', 2.2) },
  open: { body: stroke('M8 4.5H5.5a1 1 0 0 0-1 1v9a1 1 0 0 0 1 1h9a1 1 0 0 0 1-1V12M11 4.5h4.5V9M15.5 4.5 9 11', 2) },
  forward: { body: stroke('M8.5 4.5 14 10l-5.5 5.5', 2.2) },
  down: { body: stroke('M4.5 7.5 10 13l5.5-5.5', 2.2) },
  sun: {
    body: (
      <g fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
        <circle cx="10" cy="10" r="3.4" />
        <path d="M10 2.2v2M10 15.8v2M2.2 10h2M15.8 10h2M4.5 4.5l1.4 1.4M14.1 14.1l1.4 1.4M4.5 15.5l1.4-1.4M14.1 5.9l1.4-1.4" />
      </g>
    ),
  },
  moon: { body: stroke('M16.5 11.8A7 7 0 0 1 8.2 3.5a7 7 0 1 0 8.3 8.3z', 1.8) },
  auto: {
    body: (
      <>
        <circle cx="10" cy="10" r="6.8" fill="none" stroke="currentColor" strokeWidth="1.8" />
        <path d="M10 3.2a6.8 6.8 0 0 1 0 13.6z" fill="currentColor" />
      </>
    ),
  },
} satisfies Record<string, { body: ReactNode; viewBox?: string }>;

export type IconName = keyof typeof ICONS;

/** Whether a name (an item's `icon`, which a plugin chose) is one of ours. */
export const isIcon = (name: string | null | undefined): name is IconName => !!name && Object.hasOwn(ICONS, name);

export function Icon({ name }: { name: IconName }) {
  const icon: { body: ReactNode; viewBox?: string } = ICONS[name];
  return (
    <svg viewBox={icon.viewBox ?? '0 0 20 20'} aria-hidden="true">
      {icon.body}
    </svg>
  );
}
