import { BusyButton } from '../common/BusyButton';
import { Icon, type IconName } from '../common/Icon';
import { ThemeSwitch } from '../common/ThemeSwitch';
import { AGENTS } from '../../plugins';
import { useDashboardActions } from './DashboardContext';

/** On a phone, the button beside the new session's card that opens the menu. */
export function BoardMenuButton() {
  return (
    <button type="button" className="glyph menu" popoverTarget="board-menu" title="Menu" aria-label="Menu">
      <Icon name="more" />
    </button>
  );
}

/** What is about this whole web UI, not one project: its settings, each layer an entry (General:
 *  this machine's; Projects: the groups and their projects; Agents; Roles), and the colour mode. On
 *  a desk a sidebar on the page's left; on a phone a popover from BoardMenuButton, which closes on
 *  Esc or a click elsewhere. One element either way (CSS shows the popover as the sidebar). What
 *  the agents hold all the time (asking to sign one in again) is here too, drawing nothing. */
export function BoardMenu() {
  const { configureSandbox, configureProjects, configureAgents, configureRoles } = useDashboardActions();
  const hide = () => document.getElementById('board-menu')?.hidePopover();
  const entry = (label: string, name: string, icon: IconName, title: string, open: () => Promise<void>) => (
    <BusyButton className="term" onClick={() => { hide(); return open(); }} title={title} aria-label={label}>
      <Icon name={icon} /><span>{name}</span>
    </BusyButton>
  );
  return (
    <nav id="board-menu" popover="auto" aria-label="Sandbox">
      <div className="mark"><span className="lamp" />Sandbox</div>
      {entry('General settings', 'General', 'gear', "Your authentications, this machine's settings, and updating the server", configureSandbox)}
      {entry('Projects', 'Projects', 'folder', "The projects by group, each group's settings and each project's", configureProjects)}
      {entry('Agents', 'Agents', 'bot', 'What each agent takes from this machine, and signing it in', configureAgents)}
      {entry('Roles', 'Roles', 'person', 'Who an agent is, and its authentication methods per project group', configureRoles)}
      {AGENTS.map(({ name, Always }) => Always && <Always key={name} />)}
      <div className="row"><ThemeSwitch /></div>
    </nav>
  );
}
