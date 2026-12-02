// The sandbox's projects, by project group: a group is made first, then projects in it. Groups
// and projects are added and deleted at once (a group in this machine's settings, a project a file
// of its own); the form's draft of this machine's settings follows, so saving it keeps them.
import { useRef, useState } from 'react';
import { message } from '../../api/client';
import { addGroup, addProject, deleteGroup, deleteProject, getGroups } from '../../api/sessions';
import type { Group, JsonObject } from '../../api/types';
import { BusyButton } from '../common/BusyButton';
import { Card } from './Card';

interface Props {
  groups: Group[];
  /** This machine's settings as the form edits them: their "groups" follow what is added and deleted. */
  machine: JsonObject;
  query: string;
  /** A group or a project was added or deleted. */
  onChanged: () => void;
}

export function ProjectGroups({ groups, machine, query, onChanged }: Props) {
  const [listed, setListed] = useState(groups);
  const [error, setError] = useState('');
  const name = useRef<HTMLInputElement>(null);
  const act = async (what: () => Promise<Group[]>) => {
    setError('');
    try {
      const now = await what();
      setListed(now);
      const names = now.map(g => g.name).filter(Boolean);
      if (names.length) machine.groups = names;
      else delete machine.groups;
      onChanged();
      return true;
    } catch (e) {
      setError(message(e));
      return false;
    }
  };
  const reread = async () => (await getGroups()).groups;
  const add = async () => {
    if (await act(async () => (await addGroup(name.current!.value.trim())).groups) && name.current) name.current.value = '';
  };
  const remove = (g: string) => confirm(`Delete the project group ${g}?`) && act(async () => (await deleteGroup(g)).groups);
  const addTo = (group: string) => async (n: string, repo: string) => act(async () => { await addProject(n, repo, group); return reread(); });
  const removeProject = (p: string) =>
    confirm(`Delete the project ${p}? Its file goes; its repo stays where it is.`) && act(async () => { await deleteProject(p); return reread(); });

  return (
    <Card query={query} card={{
      key: 'projects', title: 'Projects', fields: [],
      description: 'Each project is part of a project group: make a group first, then add its projects under it. Added and deleted at once; a project\'s own settings are behind its gear.',
      more: ' ' + listed.flatMap(g => [g.name, ...g.projects]).join(' ').toLowerCase(),
      after: (
        <div className="entries">
          <div className="entry">
            <input ref={name} className="mono" name="new-group" placeholder="group name, e.g. work" aria-label="New group's name" spellCheck={false} />
            <BusyButton className="add" onClick={add}>+ Add group</BusyButton>
          </div>
          <p className="error" role="alert">{error}</p>
          {!listed.length && <p className="hint">Add a project group first, such as work or personal. Every project goes in a group.</p>}
          {listed.map(g => (
            <section className="project-group" key={g.name} aria-label={g.name ? 'Group ' + g.name : 'Projects in no group'}>
              <div className="entry head">
                <b>{g.name || 'In no group'}</b>
                <span className="count">{g.projects.length === 1 ? '1 project' : `${g.projects.length} projects`}</span>
                {g.name && <BusyButton className="remove" title="Delete group" aria-label={'Delete group ' + g.name} onClick={() => remove(g.name)}>✕</BusyButton>}
              </div>
              {g.name && <NewProject group={g.name} add={addTo(g.name)} />}
              {g.name && !g.projects.length && <p className="hint">No projects in this group yet.</p>}
              {g.projects.map(p => (
                <div className="entry project-row" key={p}>
                  <span className="mono">{p}</span>
                  <BusyButton className="remove" title="Delete" aria-label={'Delete project ' + p} onClick={() => removeProject(p)}>✕</BusyButton>
                </div>
              ))}
            </section>
          ))}
        </div>
      ),
    }} />
  );
}

function NewProject({ group, add }: { group: string; add: (name: string, repo: string) => Promise<boolean> }) {
  const name = useRef<HTMLInputElement>(null), repo = useRef<HTMLInputElement>(null);
  const submit = async () => {
    if (await add(name.current!.value.trim(), repo.current!.value.trim()) && name.current) name.current.value = repo.current!.value = '';
  };
  return (
    <div className="entry">
      <input ref={name} className="key mono" name={`new-project.${group}.name`} placeholder="project name" aria-label={`New project's name in ${group}`} spellCheck={false} />
      <input ref={repo} className="mono" name={`new-project.${group}.repo`} placeholder="~/code/my-app, a git URL, or empty" aria-label={`New project's repo in ${group}`} spellCheck={false} />
      <BusyButton className="add" onClick={submit}>+ Add project</BusyButton>
    </div>
  );
}
