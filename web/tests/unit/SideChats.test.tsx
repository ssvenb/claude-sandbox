import { act, fireEvent, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { SideChats } from '@ui/components/chat/SideChats';
import { Transcript } from '@ui/lib/transcript';
import { inChat } from './chat';
import { answering } from '@testing/notices';

const side = (title: string, status: Transcript['status'] = 'idle') => {
  const t = new Transcript();
  t.handle({ type: 'user', text: title });
  t.status = status;
  return t;
};
function chats(sides: Map<string, Transcript>, over: Partial<Parameters<typeof SideChats>[0]> = {}) {
  const props = { sides, ready: true, ended: false, onAsk: vi.fn(async () => 's9'), onClose: vi.fn(), onInterrupt: vi.fn(), ...over };
  const drawn = inChat(<SideChats {...props} />);
  return { ...props, ...drawn, field: screen.getByRole('textbox', { name: 'Question for the side chat', hidden: true }) as HTMLTextAreaElement };
}
const tabs = () => screen.queryAllByRole('tab', { hidden: true }).map(t => [t.textContent, t.getAttribute('aria-selected')]);
const ask = async (field: HTMLTextAreaElement, text: string) => {
  fireEvent.change(field, { target: { value: text } });
  await act(async () => { fireEvent.keyDown(field, { key: 'Enter' }); });
};

describe('SideChats', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('asks a first question in a new side chat, and shows it once it is one', async () => {
    const { field, onAsk, onClose, onInterrupt, again } = chats(new Map());
    expect(tabs()).toEqual([]);
    await ask(field, 'Why this way?');
    expect(onAsk).toHaveBeenCalledWith(null, 'Why this way?');
    expect(field.value).toBe('');
    again(<SideChats sides={new Map([['s9', side('Why this way?')]])} ready ended={false} onAsk={onAsk} onClose={onClose} onInterrupt={onInterrupt} />);
    expect(tabs()).toEqual([['Why this way?', 'true']]);
  });

  it('shows the newest side chat, a tab each, and asks on in the one shown', async () => {
    const { field, onAsk } = chats(new Map([['a', side('First')], ['b', side('Second', 'working')]]));
    expect(tabs()).toEqual([['First', 'false'], ['Second', 'true']]);
    fireEvent.click(screen.getByRole('tab', { name: 'First', hidden: true }));
    expect(tabs()).toEqual([['First', 'true'], ['Second', 'false']]);
    await ask(field, 'And?');
    expect(onAsk).toHaveBeenCalledWith('a', 'And?');
  });

  it('opens a new question beside the others, put away again from its own tab', () => {
    chats(new Map([['a', side('First')]]));
    fireEvent.click(screen.getByRole('button', { name: 'New side chat', hidden: true }));
    expect(tabs()).toEqual([['First', 'false'], ['New question', 'true']]);
    fireEvent.click(screen.getByRole('button', { name: 'Close “New question”', hidden: true }));
    expect(tabs()).toEqual([['First', 'true']]);
  });

  it('walks the tabs with the arrow keys', () => {
    chats(new Map([['a', side('First')], ['b', side('Second')]]));
    const second = screen.getByRole('tab', { name: 'Second', hidden: true });
    second.focus();
    fireEvent.keyDown(second, { key: 'ArrowRight' });
    expect(tabs()).toEqual([['First', 'true'], ['Second', 'false']]);
  });

  it('closes a side chat, and interrupts the one shown while it works', () => {
    const { onClose, onInterrupt, field } = chats(new Map([['a', side('First', 'working')]]));
    fireEvent.keyDown(field, { key: 'Escape' });
    expect(onInterrupt).toHaveBeenCalledWith('a');
    fireEvent.click(screen.getByRole('button', { name: 'Close “First”', hidden: true }));
    expect(onClose).toHaveBeenCalledWith('a');
  });

  it('puts a question that could not be sent back in the field, and says why', async () => {
    const { said } = answering();
    const { field } = chats(new Map(), { onAsk: vi.fn(async () => { throw new Error('agent busy'); }) });
    await ask(field, 'Why?');
    expect(field.value).toBe('Why?');
    expect(said).toContain('agent busy');
  });

  it('takes no question before the agent is ready, or once the session ended', () => {
    const { field, onAsk, unmount } = chats(new Map(), { ready: false });
    expect([field.disabled, field.placeholder]).toEqual([true, 'Waiting for the agent']);
    unmount();
    const ended = chats(new Map(), { ended: true });
    expect(ended.field.placeholder).toBe('Session ended');
    expect(onAsk).not.toHaveBeenCalled();
  });

  it('says it is at it while its turn runs and nothing moves', () => {
    const { container } = chats(new Map([['a', side('First', 'working')]]));
    expect(container.querySelector('.think')!.textContent).toBe('Thinking');
  });
});
