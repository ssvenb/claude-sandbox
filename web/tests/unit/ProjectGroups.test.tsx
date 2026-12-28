import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Group } from '@ui/api/types';
import { ProjectGroups } from '@ui/components/settings/ProjectGroups';
import { serve } from '@testing/fixtures';
import { answering } from '@testing/notices';

let server: ReturnType<typeof serve>;
let asked: string[];
const WORK: Group[] = [{ name: 'work', projects: ['api', 'shop'] }, { name: 'home', projects: [] }];
const show = (groups: Group[], onChanged = vi.fn()) => {
  const props = { onChanged, onEditGroup: vi.fn(), onEditProject: vi.fn(), onClose: vi.fn() };
  return { ...render(<ProjectGroups groups={groups} {...props} />), ...props };
};
const listed = () => [...document.querySelectorAll('form.sheet section')].map(s => [
  s.querySelector('.head b')!.textContent, [...s.querySelectorAll('.project-row .mono')].map(p => p.textContent)]);
const type = (name: string, value: string) =>
  fireEvent.change(screen.getByRole('textbox', { name, hidden: true }), { target: { value } });
const click = (name: string | RegExp) => act(async () => { fireEvent.click(screen.getAllByRole('button', { name, hidden: true })[0]!); });

describe('ProjectGroups', () => {
  beforeEach(() => {
    server = serve({});
    vi.stubGlobal('fetch', server.fetch);
    ({ asked } = answering(true, true, true, true));
  });
  afterEach(() => vi.unstubAllGlobals());

  it('offers only to add a group while there is none', () => {
    show([]);
    expect(screen.getByRole('textbox', { name: "New group's name", hidden: true })).toBeTruthy();
    expect(screen.queryByRole('textbox', { name: /New project's name/, hidden: true })).toBeNull();
    expect(document.querySelector('form.sheet .hint')!.textContent).toContain('No groups yet');
  });

  it('lists each group with its projects, a project added under each', () => {
    show(WORK);
    expect(listed()).toEqual([['work', ['api', 'shop']], ['home', []]]);
    expect(screen.getByRole('textbox', { name: "New project's name in home", hidden: true })).toBeTruthy();
  });

  it('adds a group at once', async () => {
    server.routes['POST /api/groups'] = { groups: [...WORK, { name: 'play', projects: [] }] };
    const { onChanged } = show(WORK);
    type("New group's name", ' play ');
    await click('Add group');
    expect(server.calls).toEqual([['POST /api/groups', { name: 'play' }]]);
    expect(listed().map(([g]) => g)).toEqual(['work', 'home', 'play']);
    expect(onChanged).toHaveBeenCalled();
  });

  it('adds a project to the group it is added under', async () => {
    server.routes['POST /api/projects'] = {};
    server.routes['GET /api/groups'] = { groups: [WORK[0]!, { name: 'home', projects: ['blog'] }] };
    show(WORK);
    type("New project's name in home", 'blog');
    type("New project's repo in home", '~/blog');
    await act(async () => { fireEvent.click(document.querySelector('[aria-label="Group home"] .add')!); });
    expect(server.calls[0]).toEqual(['POST /api/projects', { name: 'blog', repo: '~/blog', group: 'home' }]);
    expect(listed()).toEqual([['work', ['api', 'shop']], ['home', ['blog']]]);
  });

  it('deletes a group or a project once you say yes, and says why it could not', async () => {
    server.routes['DELETE /api/groups/work'] = new Error("a project group to remove is still used by project api");
    server.routes['DELETE /api/projects/shop'] = {};
    server.routes['GET /api/groups'] = { groups: [{ name: 'work', projects: ['api'] }, WORK[1]!] };
    show(WORK);
    await click('Delete group work');
    expect(asked).toEqual(['Delete the project group work? Its settings go with it.']);
    expect(screen.getByRole('alert', { hidden: true }).textContent).toContain('still used by project api');
    await click('Delete project shop');
    expect(asked.at(-1)).toBe('Delete the project shop? Its file goes; its repo stays where it is.');
    expect(listed()).toEqual([['work', ['api']], ['home', []]]);
  });

  it('keeps a group or a project you said no to', async () => {
    answering(false, false);
    show(WORK);
    await click('Delete group work');
    await click('Delete project shop');
    expect(server.calls).toEqual([]);
    expect(listed()).toEqual([['work', ['api', 'shop']], ['home', []]]);
  });

  it('lists projects in no group last, with nothing to add to them', () => {
    show([...WORK, { name: '', projects: ['stray'] }]);
    expect(listed()[2]).toEqual(['In no group', ['stray']]);
    expect(screen.queryByRole('button', { name: 'Delete group ', hidden: true })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Settings of group ', hidden: true })).toBeNull();  // no group: no settings
  });

  it("opens a group's settings or a project's from its gear, and closes", () => {
    const { onEditGroup, onEditProject, onClose } = show(WORK);
    fireEvent.click(screen.getByRole('button', { name: 'Settings of group home', hidden: true }));
    expect(onEditGroup).toHaveBeenCalledWith('home');
    fireEvent.click(screen.getByRole('button', { name: 'Settings of project shop', hidden: true }));
    expect(onEditProject).toHaveBeenCalledWith('shop');
    fireEvent.click(screen.getByRole('button', { name: 'Close', hidden: true }));
    expect(onClose).toHaveBeenCalled();
  });
});
