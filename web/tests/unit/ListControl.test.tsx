import { fireEvent, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { render } from '@testing-library/react';
import type { JsonObject } from '@ui/api/types';
import { Field } from '@ui/components/settings/Field';
import { FormContext } from '@ui/components/settings/FormContext';
import { slot } from '@ui/components/settings/slots';
import { control } from './controls';

const add = () => fireEvent.click(screen.getByRole('button', { name: 'Add' }));

describe('ListControl', () => {
  it('edits a list of text, a row each, and unsets it when the last row goes', () => {
    const { draft } = control({ type: 'list' }, ['a', 'b']);
    const rows = screen.getAllByRole('textbox') as HTMLInputElement[];
    expect(rows.map(r => r.value)).toEqual(['a', 'b']);
    fireEvent.change(rows[1]!, { target: { value: 'B' } });
    expect(draft).toEqual({ value: ['a', 'B'] });
    fireEvent.click(screen.getByRole('button', { name: 'Remove a' }));
    expect(draft).toEqual({ value: ['B'] });
    fireEvent.click(screen.getByRole('button', { name: 'Remove B' }));
    expect(draft).toEqual({});
  });

  it('adds an empty row, its input focused', () => {
    const { draft } = control({ type: 'list' });
    add();
    expect(draft).toEqual({ value: [''] });
  });

  it('writes numbers into a list of integers', () => {
    const { draft } = control({ type: 'list', items: { type: 'integer' } }, [1]);
    fireEvent.change(screen.getByRole('textbox'), { target: { value: '7' } });
    expect(draft).toEqual({ value: [7] });
  });

  it("offers every role but the one being edited, all ticked while unset (WEB-146, WEB-156, ORC-83)", () => {
    const draft: JsonObject = {};
    const form = { changed: () => {}, mark: () => {}, roles: ['lead', 'coder', 'reviewer'], role: 'lead' };
    const spec = { key: 'value', type: 'list' as const, items: { type: 'role' as const }, default: 'all' };
    render(<FormContext value={form}><Field spec={spec} slot={slot(() => draft, 'value')} name="value" /></FormContext>);
    const boxes = () => screen.getAllByRole('checkbox') as HTMLInputElement[];
    expect(boxes().map(b => b.name)).toEqual(['value.coder', 'value.reviewer']);
    expect(boxes().map(b => b.checked)).toEqual([true, true]);
    fireEvent.click(boxes()[0]!);
    expect(draft).toEqual({ value: ['reviewer'] });
  });

  it("in a project group's section, offers no role that orchestrates that group, ticked or not (ORC-83)", () => {
    const draft: JsonObject = { value: ['boss', 'gone'] };
    const form = { changed: () => {}, mark: () => {}, roles: ['lead', 'boss', 'homelead', 'reviewer'], role: 'lead',
      roleOrchestrates: { lead: ['work'], boss: ['work'], homelead: ['home'] } };
    const spec = { key: 'value', type: 'list' as const, items: { type: 'role' as const }, default: 'all' };
    const name = 'groupSettings.work.plugins.orchestrator.roles';
    render(<FormContext value={form}><Field spec={spec} slot={slot(() => draft, 'value')} name={name} /></FormContext>);
    const boxes = screen.getAllByRole('checkbox') as HTMLInputElement[];
    expect(boxes.map(b => b.name.slice(name.length + 1))).toEqual(['homelead', 'reviewer', 'gone']);
  });

  it("shows a role roles.json lacks ticked, marked as no such role, to be taken out (WEB-146)", () => {
    const draft: JsonObject = { value: ['coder', 'ghost'] };
    const form = { changed: () => {}, mark: () => {}, roles: ['lead', 'coder', 'reviewer'], role: 'lead' };
    const spec = { key: 'value', type: 'list' as const, items: { type: 'role' as const } };
    render(<FormContext value={form}><Field spec={spec} slot={slot(() => draft, 'value')} name="value" /></FormContext>);
    const boxes = () => screen.getAllByRole('checkbox') as HTMLInputElement[];
    expect(boxes().map(b => [b.name, b.checked, b.parentElement!.textContent])).toEqual([
      ['value.coder', true, 'coder'], ['value.reviewer', false, 'reviewer'], ['value.ghost', true, 'ghost (no such role)']]);
    fireEvent.click(boxes()[2]!);
    expect(draft).toEqual({ value: ['coder'] });
  });

  it('leaves a list with "default": "all" unset once every box is ticked again (WEB-156)', () => {
    const draft: JsonObject = { value: ['reviewer'] };
    const form = { changed: () => {}, mark: () => {}, roles: ['lead', 'coder', 'reviewer'], role: 'lead' };
    const spec = { key: 'value', type: 'list' as const, items: { type: 'role' as const }, default: 'all' };
    render(<FormContext value={form}><Field spec={spec} slot={slot(() => draft, 'value')} name="value" /></FormContext>);
    const boxes = screen.getAllByRole('checkbox') as HTMLInputElement[];
    expect(boxes.map(b => b.checked)).toEqual([false, true]);
    fireEvent.click(boxes[0]!);
    expect(draft.value).toBeUndefined();
  });

  it('ticks a list of a few choices as chips', () => {
    const { draft } = control({ type: 'list', items: { type: 'enum', choices: ['x', 'y', 'z'] } }, ['y']);
    const boxes = screen.getAllByRole('checkbox') as HTMLInputElement[];
    expect(boxes.map(b => b.checked)).toEqual([false, true, false]);
    fireEvent.click(boxes[0]!);
    expect(draft).toEqual({ value: ['y', 'x'] });
  });

  it('folds an object entry under its name, unfolded while it has none, and writes its fields', () => {
    const items = { type: 'object' as const, title: 'name', fields: [{ key: 'name', type: 'string' as const }, { key: 'kind', type: 'enum' as const, choices: ['a', 'b'] }] };
    const { draft, container } = control({ type: 'list', items }, [{ name: 'work', kind: 'a' }]);
    const head = container.querySelector('.item .toggle')!;
    expect(head.getAttribute('aria-expanded')).toBe('false');
    expect(head.textContent).toContain('a');  // the choice it was given first
    fireEvent.click(head);
    expect(head.getAttribute('aria-expanded')).toBe('true');
    add();
    expect(draft.value).toEqual([{ name: 'work', kind: 'a' }, {}]);
    expect(container.querySelectorAll('.item .toggle')[1]!.getAttribute('aria-expanded')).toBe('true');
  });

  it('moves an object entry up, its order kept (an agent\'s profiles in order: WEB-159)', () => {
    const items = { type: 'object' as const, title: 'name', fields: [{ key: 'name', type: 'string' as const }] };
    const { draft } = control({ type: 'list', items }, [{ name: 'a' }, { name: 'b' }, { name: 'c' }]);
    expect(screen.queryByRole('button', { name: 'Move a up' })).toBeNull();  // the first has nowhere to go
    fireEvent.click(screen.getByRole('button', { name: 'Move c up' }));
    expect(draft.value).toEqual([{ name: 'a' }, { name: 'c' }, { name: 'b' }]);
    fireEvent.click(screen.getByRole('button', { name: 'Move c up' }));
    expect(draft.value).toEqual([{ name: 'c' }, { name: 'a' }, { name: 'b' }]);
  });

  it('groups objects by a field, the new ones on top', () => {
    const items = { type: 'object' as const, title: 'name', groupBy: 'type', fields: [{ key: 'name' }, { key: 'type' }] };
    const { container } = control({ type: 'list', items }, [{ name: 'b', type: 'ssh' }, { name: 'a', type: 'gcp' }, { name: 'c' }]);
    expect([...container.querySelectorAll('h5')].map(h => h.textContent)).toEqual(['No type', 'gcp', 'ssh']);
    add();
    expect(container.querySelector('.entries > .item b')!.textContent).toBe('#4');
  });

  describe('with suggestions', () => {
    afterEach(() => vi.unstubAllGlobals());
    const serve = (body: unknown, ok = true) => {
      const fetch = vi.fn(async () => ({ ok, json: async () => body }));
      vi.stubGlobal('fetch', fetch);
      return fetch;
    };
    const items = (url: string) => ({ type: 'string' as const, suggest: 'connectors', suggestFrom: url });

    it('ticks what is available, a checkbox each, and keeps a ticked one no longer there', async () => {
      const fetch = serve({ connectors: ['Google Drive', 'Notion', 'Linear'], servers: [] });
      const { draft } = control({ type: 'list', items: items('/s1') }, ['Notion', 'Gone']);
      await screen.findByRole('checkbox', { name: 'Google Drive' });
      const boxes = screen.getAllByRole('checkbox') as HTMLInputElement[];
      expect(boxes.map(b => [b.name.split('.').at(-1), b.checked])).toEqual(
        [['Google Drive', false], ['Notion', true], ['Linear', false], ['Gone', true]]);
      expect(screen.queryByRole('textbox')).toBeNull();
      expect(screen.queryByRole('button', { name: 'Add' })).toBeNull();
      fireEvent.click(screen.getByRole('checkbox', { name: 'Google Drive' }));
      expect(draft).toEqual({ value: ['Notion', 'Gone', 'Google Drive'] });
      fireEvent.click(screen.getByRole('checkbox', { name: 'Gone' }));
      fireEvent.click(screen.getByRole('checkbox', { name: 'Notion' }));
      expect(draft).toEqual({ value: ['Google Drive'] });
      expect(fetch).toHaveBeenCalledWith('/s1', undefined);
    });

    it('shows nothing when none is available', async () => {
      const fetch = serve({ connectors: [] });
      const { container } = control({ type: 'list', items: items('/s4') });
      await vi.waitFor(() => expect(fetch).toHaveBeenCalled());
      await new Promise(r => setTimeout(r));
      expect(container.querySelector('.control')!.textContent).toBe('');
      expect(screen.queryByRole('textbox')).toBeNull();
      expect(screen.queryByRole('button', { name: 'Add' })).toBeNull();
    });

    it('shows nothing when the agent cannot say, but what is ticked, to untick', async () => {
      serve({ connectors: 'sign in to Claude on this machine' });
      const { draft, container } = control({ type: 'list', items: items('/s2') }, ['Notion']);
      fireEvent.click(await screen.findByRole('checkbox', { name: 'Notion' }));
      expect(draft).toEqual({});
      expect(container.textContent).not.toContain('sign in');
      expect(screen.queryByRole('textbox')).toBeNull();
    });

    it('shows nothing when they cannot be fetched', async () => {
      const fetch = serve({ error: 'claude is not installed' }, false);
      const { container } = control({ type: 'list', items: items('/s3') });
      await vi.waitFor(() => expect(fetch).toHaveBeenCalled());
      await new Promise(r => setTimeout(r));
      expect(container.textContent).not.toContain('claude is not installed');
      expect(screen.queryByRole('textbox')).toBeNull();
    });
  });
});
