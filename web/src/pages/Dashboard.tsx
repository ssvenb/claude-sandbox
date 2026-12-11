// The dashboard: on top, the first message of a new session; under it, across the page, the project
// groups' runs (the orchestrators); under that, on the left what is running on the projects, by
// project group, project and branch, and on the right each project, by project group, with what its
// plugins list.
import { useCallback, useEffect, useMemo, useState } from 'react';
import { getAuth, getConfig, getGroup, getGroups, getMachine, getRoles } from '../api/sessions';
import { groupsOf } from '../components/settings/slots';
import type { Session, Start } from '../api/types';
import { Loading } from '../components/common/Spinner';
import { ThemeSwitch } from '../components/common/ThemeSwitch';
import { BoardMenu, BoardMenuButton } from '../components/dashboard/BoardMenu';
import { DashboardContext, type DashboardActions } from '../components/dashboard/DashboardContext';
import { NewSession, type Branches, type Pick } from '../components/dashboard/NewSession';
import { NoProjects } from '../components/dashboard/NoProjects';
import { ProjectPanel } from '../components/dashboard/ProjectPanel';
import { Orchestrators } from '../components/dashboard/Orchestrators';
import { RolePrompt } from '../components/dashboard/RolePrompt';
import { RunningSessions } from '../components/dashboard/RunningSessions';
import { SettingsDialog } from '../components/settings/SettingsDialog';
import { useSettingsWindow } from '../hooks/useSettingsWindow';
import { projectName, startedBy } from '../lib/session';
import { useDashboard } from '../hooks/useDashboard';
import { branchesIn, endedIn, isLive, listedIn, runsFor, tiedItems } from '../lib/board';
import { branchChoices, branchOf } from '../lib/branches';
import { roleFor, sessionFor } from '../lib/resolve';
import type { RoleInfo } from '../api/types';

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
    const [roles, machine, { groups: listed }] = await Promise.all([getRoles(), getMachine(), getGroups()]);
    const groupAgents = Object.fromEntries(listed.flatMap(g => (g.name && g.agent ? [[g.name, g.agent]] : [])));
    return { roles, role, groups: groupsOf(machine), groupAgents };
  }), [open]);
  const configureSandbox = useCallback(() => open([{ label: 'General' }], async () => {
    const [auth, machine, roles] = await Promise.all([getAuth(), getMachine(), getRoles()]);
    return { auth, machine, roles };
  }), [open]);
  const configureProjects = useCallback(() => open([{ label: 'Projects' }], async () => ({ projects: (await getGroups()).groups })), [open]);
  const editGroup = useCallback((group: string) => void open([{ label: 'Projects' }, { label: group }], async () => ({ group, declared: await getGroup(group) })), [open]);
  const configureAgents = useCallback(() => open([{ label: 'Agents' }], async () => ({ agents: await getMachine() })), [open]);
  // Continue on this branch: the start box set to a session's role, project and branch, at the top of the page.
  const [pick, setPick] = useState<Pick>();
  const continueOn = useCallback((project: string, branch: string, role: string) => {
    setPick(p => ({ role, project, branch, n: (p?.n ?? 0) + 1 }));
    window.scrollTo({ top: 0 });
  }, []);
  // An item's start (an issue's Resolve): as its role, else the one picked in a prompt where there
  // are several; then a session on the project, or the run of its group where the role orchestrates
  // that group (WEB-176..WEB-183).
  const [asking, setAsking] = useState<{ what: string; roles: RoleInfo[]; answer: (role: string | null) => void }>();
  const startItem = useCallback(async (project: string, item: Start) => {
    const choice = roleFor(item, state.roles);
    if ('error' in choice) {
      alert(choice.error);
      return;
    }
    const role = 'ask' in choice
      ? await new Promise<string | null>(answer => setAsking({ what: item.label, roles: choice.ask, answer }))
      : choice.role;
    setAsking(undefined);
    if (role === null) return;  // cancelled: nothing starts
    await start(sessionFor(project, item.task, role, {
      groups: state.groups ?? [], projectGroups: state.project_groups, roles: state.roles, repo: plugins[project]?.repo,
    }));
  }, [state, plugins, start]);
  const actions = useMemo<DashboardActions>(() => ({ start, startItem, stop, remove, show, openItem, configure, configureSandbox, configureProjects, configureAgents, configureRoles, continueOn }),
    [start, startItem, stop, remove, show, openItem, configure, configureSandbox, configureProjects, configureAgents, configureRoles, continueOn]);
  // …asked by a session's page: /?continue=<session id>, once its project's branches are known.
  const asked = new URLSearchParams(location.search).get('continue');
  const askedSession = asked ? state.sessions.find(s => s.id === asked) : undefined;
  const askedReady = !!askedSession && !!plugins[askedSession.project];
  useEffect(() => {
    if (!askedSession || !askedReady) return;
    continueOn(askedSession.project, branchOf(askedSession, plugins[askedSession.project]), askedSession.role);
    history.replaceState(null, '', location.pathname + location.hash);
  }, [askedReady]);  // once, when it can be answered

  const itemsOf = (s: Session) => tiedItems(state, plugins, s);
  const byOf = (s: Session) => startedBy(s, state.sessions);
  const endedOf = (sessions: Session[]) => sessions.map(session => ({
    session, items: itemsOf(session), resumable: !!session.run_id && !isLive(state, session.run_id),
    branch: session.project ? branchOf(session, plugins[session.project]) : '',
  }));
  const branches: Record<string, Branches> = Object.fromEntries(state.projects.map(p => {
    const info = plugins[p];
    const error = info?.branches_error ?? (info && !info.branches ? 'no plugin of the project lists its branches' : null);
    return [p, { choices: branchChoices(p, info, state.sessions, state.roles), error }];
  }));
  const projectGroups = state.groups ?? [];
  // The projects by project group, in the order settings.json lists them; those of no group it
  // defines last, with an error on their panels (WEB-172, WEB-173, CFG-19).
  const groupOf = (p: string) => projectGroups.includes(state.project_groups[p] ?? '') ? state.project_groups[p]! : '';
  const clusters = [...projectGroups, ''].map(group => ({ group, projects: state.projects.filter(p => groupOf(p) === group) }))
    .filter(c => c.projects.length);
  const problemOf = (p: string) => groupOf(p) ? undefined
    : `Its file's group must name one of the project groups in settings.json (there: ${projectGroups.join(', ') || 'none'}); `
      + `it names ${state.project_groups[p] ? `'${state.project_groups[p]}'` : 'none'}.`;
  const running = clusters.map(({ group, projects }) => ({
    group, projects: projects.map(project => ({ project, branches: branchesIn(state, plugins, project) })).filter(p => p.branches.length),
  })).filter(c => c.projects.length);
  const orchestrators = projectGroups.map(group => ({ group, runs: runsFor(state, group) })).filter(g => g.runs.length);

  return (
    <DashboardContext value={actions}>
      <main id="board">
        <BoardMenu />
        {!loaded ? <Loading as="p" text="Reading your projects" /> : (
          <>
            <div className="top">
              {!!state.projects.length && <NewSession projects={state.projects} groups={projectGroups} projectGroups={state.project_groups} roles={state.roles} branches={branches} pick={pick} />}
              <BoardMenuButton />
              <ThemeSwitch />
            </div>
            {!!orchestrators.length && <Orchestrators groups={orchestrators} itemsOf={itemsOf} roles={state.roles} />}
            {state.projects.length ? (
              <div className={'board' + (running.length ? '' : ' quiet')}>
                {!!running.length && <RunningSessions clusters={running} itemsOf={itemsOf} startedBy={byOf} roles={state.roles} />}
                <aside className="projects">
                  <h2 className="band">Projects</h2>
                  {/* A group's panels in a box of their own, which the columns go in: the side scrolls, the box is as tall as they are. */}
                  {clusters.map(({ group, projects }) => (
                    <section key={'@' + group} className="cluster">
                      {group && <h3 className="cluster" title={`Project group ${group}`}>{group}</h3>}
                      <div className="panels">
                        {projects.map(project => {
                          const info = plugins[project];
                          return <ProjectPanel key={project} project={project} info={info} problem={problemOf(project)} lists={info ? listedIn(state, project, info) : []} ended={endedOf(endedIn(state, project))} />;
                        })}
                      </div>
                    </section>
                  ))}
                </aside>
              </div>
            ) : <NoProjects file={state.projects_file} />}
          </>
        )}
      </main>
      {asking && <RolePrompt what={asking.what} roles={asking.roles} onPick={asking.answer} />}
      <SettingsDialog settings={settings} onClose={close} onEditRole={editRole} onEditGroup={editGroup} onEditProject={p => void configure(p)} onOpenProjects={() => void configureProjects()} onOpenRoles={() => void configureRoles()} onSaved={project => (project ? [project] : state.projects).forEach(p => void reload(p))} />
    </DashboardContext>
  );
}
