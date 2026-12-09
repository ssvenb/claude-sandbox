import { act, fireEvent, render, screen } from '@testing-library/react';
import { createRef } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { AgentInfo } from '@ui/api/events';
import { Composer, type ComposerHandle } from '@ui/components/chat/Composer';

const commands = [{ name: 'compact', description: 'Shrinks the context' }, { name: 'review', hint: '[pr]' }, { name: 'clear' }, { name: 'pr-comments' }];

function composer(over: Partial<Parameters<typeof Composer>[0]> = {}) {
  const props = {
    session: 'ab12', info: { commands } as AgentInfo, ready: true, ended: false, working: false, halting: false,
    onSend: vi.fn(), onInterrupt: vi.fn(), ...over,
  };
  const drawn = render(<Composer {...props} />);
  return { ...props, ...drawn, field: screen.getByRole('textbox', { name: 'Message to the agent' }) as HTMLTextAreaElement };
}
const type = (field: HTMLTextAreaElement, text: string) => fireEvent.change(field, { target: { value: text } });
const offered = () => screen.queryAllByRole('option').map(o => o.querySelector('b')!.textContent);

describe('Composer', () => {
  afterEach(() => sessionStorage.clear());

  it("offers no model or effort to pick: a role sets those per project group", () => {
    composer({ info: { commands, model: 'opus', effort: 'high' } });
    expect(screen.queryByRole('combobox')).toBeNull();
    expect(document.querySelector('#model, #effort')).toBeNull();
  });

  it('sends what is written on Enter, and empties the field', () => {
    const { field, onSend } = composer();
    type(field, 'Fix the login');
    fireEvent.keyDown(field, { key: 'Enter' });
    expect(onSend).toHaveBeenCalledWith('Fix the login', [], []);
    expect(field.value).toBe('');
  });

  it('starts a new line on Shift+Enter, and sends nothing empty', () => {
    const { field, onSend } = composer();
    fireEvent.keyDown(field, { key: 'Enter', shiftKey: true });
    type(field, '   ');
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(onSend).not.toHaveBeenCalled();
  });

  it('keeps what was written and not sent through a reload, for its session', () => {
    const first = composer();
    type(first.field, 'half a thought');
    first.unmount();
    expect(composer().field.value).toBe('half a thought');
  });

  it("offers the agent's commands as a slash is typed, what begins with it first", () => {
    const { field } = composer();
    type(field, '/');
    expect(offered()).toEqual(['/compact', '/review', '/clear', '/pr-comments']);
    type(field, '/c');
    expect(offered()).toEqual(['/compact', '/clear', '/pr-comments']);
    type(field, '/c ');
    expect(offered()).toEqual([]);
  });

  it('walks the commands with the arrow keys and takes one with Tab or Enter', () => {
    const { field, onSend } = composer();
    type(field, '/');
    fireEvent.keyDown(field, { key: 'ArrowUp' });
    expect(screen.getByRole('option', { selected: true }).textContent).toContain('/pr-comments');
    fireEvent.keyDown(field, { key: 'ArrowDown' });
    fireEvent.keyDown(field, { key: 'ArrowDown' });
    fireEvent.keyDown(field, { key: 'Tab' });
    expect(field.value).toBe('/review ');
    expect(offered()).toEqual([]);
    type(field, '/clear');
    fireEvent.keyDown(field, { key: 'Enter' });  // typed whole: sent, not taken
    expect(onSend).toHaveBeenCalledWith('/clear', [], []);
  });

  it('closes the commands on Escape, and takes one clicked', () => {
    const { field } = composer();
    type(field, '/re');
    fireEvent.keyDown(field, { key: 'Escape' });
    expect(offered()).toEqual([]);
    type(field, '/r');
    fireEvent.mouseDown(screen.getByRole('option', { name: /review/ }));
    expect(field.value).toBe('/review ');
  });

  it('waits for the agent to say what its commands are', () => {
    const { field, container } = composer({ ready: false, info: {} });
    type(field, '/');
    expect(container.querySelector('#menu')!.hasAttribute('hidden')).toBe(false);
    expect(offered()).toEqual([]);
  });

  it('sends pictures as pictures and any other file as a file', async () => {
    const { container, field, onSend } = composer();
    const files = [new File(['png'], 'a.png', { type: 'image/png' }), new File(['txt'], 'notes.txt', { type: 'text/plain' })];
    await act(async () => { fireEvent.change(container.querySelector('input[type=file]')!, { target: { files } }); });
    await vi.waitFor(() => expect(container.querySelectorAll('.shot')).toHaveLength(2));
    fireEvent.keyDown(field, { key: 'Enter' });
    expect(onSend).toHaveBeenCalledWith('', [{ type: 'image/png', data: btoa('png') }], [{ name: 'notes.txt', data: btoa('txt') }]);
  });

  it('takes a message back into the field', () => {
    const handle = createRef<ComposerHandle>();
    const { field, container } = composer({ handle });
    act(() => handle.current!.put('Again', [{ type: 'image/png', data: 'eA==' }], [{ name: 'a.txt', data: 'eQ==' }]));
    expect(field.value).toBe('Again');
    expect(container.querySelectorAll('.shot')).toHaveLength(2);
  });

  it('interrupts while the agent works, and sends nothing once the session ended', () => {
    const working = composer({ working: true });
    fireEvent.click(screen.getByRole('button', { name: 'Interrupt' }));
    expect(working.onInterrupt).toHaveBeenCalled();
    working.unmount();
    const { field, container } = composer({ ended: true });
    expect([field.disabled, field.placeholder]).toEqual([true, 'Session ended']);
    expect((container.querySelector('#halt') as HTMLButtonElement).hidden).toBe(true);
  });
});
