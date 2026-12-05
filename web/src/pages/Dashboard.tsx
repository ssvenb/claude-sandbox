// The dashboard: on top, the first message of a new session; under it, on the left what is
// running, grouped by project (a project group's orchestrators first), and on the right each project
// with what its plugins list, then each project group with its ended orchestrators.
import { useCallback, useMemo } from 'react';
import { getAuth, getConfig, getGroup, getGroups, getMachine, getRoles } from '../api/sessions';
import { groupsOf } from '../components/settings/slots';
import type { Session } from '../api/types';
import { Loading } from '../components/common/Spinner';
import { ThemeSwitch } from '../components/common/ThemeSwitch';
import { BoardMenu, BoardMenuButton } from '../components/dashboard/BoardMenu';
import { DashboardContext, type DashboardActions } from '../components/dashboard/DashboardContext';
import { GroupPanel } from '../components/dashboard/GroupPanel';
import { NewSession } from '../components/dashboard/NewSession';
import { NoProjects } from '../components/dashboard/NoProjects';
import { ProjectPanel } from '../components/dashboard/ProjectPanel';
import { RunningSessions } from '../components/dashboard/RunningSessions';
import { SettingsDialog } from '../components/settings/SettingsDialog';
import { useSettingsWindow } from '../hooks/useSettingsWindow';
import { projectName, startedBy } from '../lib/session';
import { useDashboard } from '../hooks/useDashboard';
import { endedFor, endedIn, isLive, listedIn, runningFor, runningIn, tiedItems } from '../lib/board';
import { openPulls } from '../lib/items';

export default function Dashboard() {
  const board = useDashboard();
  const { state, plugins, loaded, reload, start, stop, remove, show, openItem } = board;
  const { settings, open, close } = useSettingsWindow();
  const configure = useCallback((project: string) => open([{ label: 'Projects' }, { label: projectName(project) }], async () => {
    const [declared, machine] = await Promise.all([getConfig(project), getMachine()]);
    return { project, declared, groups: groupsOf(machine) };
  }), [open]);
  const configureRoles = useCallback(() => open([{ label: 'Roles' }], async () => ({ roles: await getRoles() })), [open]);
  const editRole = useCallback((role: string) => void open([{ label: 'Roles' }, { label: role }], async () => {
    const [roles, machine] = await Promise.all([getRoles(), getMachine()]);
    return { roles, role, groups: groupsOf(machine) };
  }), [open]);
  const configureSandbox = useCallback(() => open([{ label: 'General' }], async () => {
    const [auth, machine] = await Promise.all([getAuth(), getMachine()]);
    return { auth, machine };
  }), [open]);
  const configureProjects = useCallback(() => open([{ label: 'Projects' }], async () => ({ projects: (await getGroups()).groups })), [open]);
  const editGroup = useCallback((group: string) => void open([{ label: 'Projects' }, { label: group }], async () => ({ group, declared: await getGroup(group) })), [open]);
  const configureAgents = useCallback(() => open([{ label: 'Agents' }], async () => ({ agents: await getMachine() })), [open]);
  const actions = useMemo<DashboardActions>(() => ({ start, stop, remove, show, openItem, configure, configureSandbox, configureProjects, configureAgents, configureRoles }),
    [start, stop, remove, show, openItem, configure, configureSandbox, configureProjects, configureAgents, configureRoles]);

  const itemsOf = (s: Session) => tiedItems(state, plugins, s);
  const byOf = (s: Session) => startedBy(s, state.sessions);
  const endedOf = (sessions: Session[]) => sessions.map(session => ({
    session, items: itemsOf(session), resumable: !!session.run_id && !isLive(state, session.run_id),
  }));
  const pulls = Object.fromEntries(state.projects.map(p => [p, openPulls(plugins[p])]));
  const projectGroups = state.groups ?? [];
  const groups = [
    ...projectGroups.map(group => ({ project: '', group, sessions: runningFor(state, group) })),
    ...state.projects.map(project => ({ project, sessions: runningIn(state, project) })),
  ].filter(g => g.sessions.length);

  return (
    <DashboardContext value={actions}>
      <main id="board">
        <BoardMenu />
        {!loaded ? <Loading as="p" text="Reading your projects" /> : (
          <>
            <div className="top">
              {!!state.projects.length && <NewSession projects={state.projects} groups={projectGroups} roles={state.roles} pulls={pulls} />}
              <BoardMenuButton />
              <ThemeSwitch />
            </div>
            {state.projects.length ? (
              <div className={'board' + (groups.length ? '' : ' quiet')}>
                {!!groups.length && <RunningSessions groups={groups} itemsOf={itemsOf} startedBy={byOf} roles={state.roles} />}
                <aside className="projects">
                  <h2 className="band">Projects</h2>
                  {state.projects.map(project => {
                    const info = plugins[project];
                    return <ProjectPanel key={project} project={project} info={info} lists={info ? listedIn(state, project, info) : []} ended={endedOf(endedIn(state, project))} />;
                  })}
                  {projectGroups.map(group => {
                    const ended = endedFor(state, group);
                    return !!ended.length && <GroupPanel key={'@' + group} group={group} ended={endedOf(ended)} />;
                  })}
                </aside>
              </div>
            ) : <NoProjects file={state.projects_file} />}
          </>
        )}
      </main>
      <SettingsDialog settings={settings} onClose={close} onEditRole={editRole} onEditGroup={editGroup} onEditProject={p => void configure(p)} onOpenProjects={() => void configureProjects()} onOpenRoles={() => void configureRoles()} onSaved={project => (project ? [project] : state.projects).forEach(p => void reload(p))} />
    </DashboardContext>
  );
}
