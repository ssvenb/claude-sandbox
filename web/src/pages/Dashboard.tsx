// The dashboard: on top, the first message of a new session; under it, on the left what is
// running, grouped by project, and on the right each project with what its plugins list.
import { useCallback, useMemo, useRef, useState } from 'react';
import { message } from '../api/client';
import { getAuth, getConfig, getMachine, getRoles } from '../api/sessions';
import type { Session } from '../api/types';
import { Loading } from '../components/common/Spinner';
import { ThemeSwitch } from '../components/common/ThemeSwitch';
import { BoardMenu, BoardMenuButton } from '../components/dashboard/BoardMenu';
import { DashboardContext, type DashboardActions } from '../components/dashboard/DashboardContext';
import { NewSession } from '../components/dashboard/NewSession';
import { NoProjects } from '../components/dashboard/NoProjects';
import { ProjectPanel } from '../components/dashboard/ProjectPanel';
import { RunningSessions } from '../components/dashboard/RunningSessions';
import { SettingsDialog, type OpenSettings } from '../components/settings/SettingsDialog';
import { useDashboard } from '../hooks/useDashboard';
import { useLatest } from '../hooks/useLatest';
import { endedIn, isLive, listedIn, runningIn, tiedItems } from '../lib/board';

type DistributiveOmit<T, K extends PropertyKey> = T extends unknown ? Omit<T, K> : never;

export default function Dashboard() {
  const board = useDashboard();
  const { state, plugins, loaded, reload, start, stop, remove, show, openItem } = board;
  const [settings, setSettings] = useState<OpenSettings | null>(null);
  const openings = useRef(0);

  // Opens what `read` gives, or says why it could not be read.
  const open = useCallback(async (read: () => Promise<DistributiveOmit<OpenSettings, 'opening'>>) => {
    try {
      const what = await read();
      setSettings({ ...what, opening: ++openings.current } as OpenSettings);
    } catch (e) {
      alert(message(e));
    }
  }, []);
  const configure = useCallback((project: string) => open(async () => {
    const [declared, roles] = await Promise.all([getConfig(project), getRoles()]);
    return { project, declared, roles: Object.keys(roles.config) };
  }), [open]);
  const configureRoles = useCallback(() => open(async () => ({ roles: await getRoles() })), [open]);
  const editRole = useCallback((role: string) => void open(async () => ({ roles: await getRoles(), role })), [open]);
  const configureMachine = useCallback(() => open(async () => ({ machine: await getMachine() })), [open]);
  const projects = useLatest(state.projects);
  const configureSandbox = useCallback(async () => {
    try {
      const auth = await getAuth();
      setSettings({ auth, projects: projects.current, opening: ++openings.current });
    } catch (e) {
      alert(message(e));
    }
  }, [projects]);
  const actions = useMemo<DashboardActions>(() => ({ start, stop, remove, show, openItem, configure, configureSandbox, configureRoles, configureMachine }),
    [start, stop, remove, show, openItem, configure, configureSandbox, configureRoles, configureMachine]);

  const itemsOf = (s: Session) => tiedItems(state, plugins, s);
  const groups = state.projects.map(project => ({ project, sessions: runningIn(state, project) })).filter(g => g.sessions.length);

  return (
    <DashboardContext value={actions}>
      <main id="board">
        <BoardMenu />
        {!loaded ? <Loading as="p" text="Reading your projects" /> : (
          <>
            <div className="top">
              {!!state.projects.length && <NewSession projects={state.projects} roles={state.roles} />}
              <BoardMenuButton />
              <ThemeSwitch />
            </div>
            {state.projects.length ? (
              <div className={'board' + (groups.length ? '' : ' quiet')}>
                {!!groups.length && <RunningSessions groups={groups} itemsOf={itemsOf} />}
                <aside className="projects">
                  <h2 className="band">Projects</h2>
                  {state.projects.map(project => {
                    const info = plugins[project];
                    const ended = endedIn(state, project).map(session => ({
                      session, items: itemsOf(session), resumable: !!session.run_id && !isLive(state, session.run_id),
                    }));
                    return <ProjectPanel key={project} project={project} info={info} lists={info ? listedIn(state, project, info) : []} ended={ended} />;
                  })}
                </aside>
              </div>
            ) : <NoProjects file={state.projects_file} />}
          </>
        )}
      </main>
      <SettingsDialog settings={settings} onClose={() => setSettings(null)} onEditRole={editRole} onSaved={project => (project ? [project] : state.projects).forEach(p => void reload(p))} />
    </DashboardContext>
  );
}
