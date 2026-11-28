import { act, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { Pane, PaneToggle } from '@ui/components/chat/Pane';
import type { PaneState } from '@ui/hooks/usePane';

const pane = (over: Partial<PaneState> = {}): PaneState =>
  ({ width: 300, shut: false, min: 200, max: 400, resize: vi.fn(), toggle: vi.fn(), reset: vi.fn(), ...over });
const splitter = () => screen.getByRole('separator', { name: 'Width of the changed files' });

describe('Pane', () => {
  it('says how wide it is, as a splitter does', () => {
    render(<Pane side="left" what="changed files" pane={pane()}>x</Pane>);
    const s = splitter();
    expect([s.getAttribute('aria-valuenow'), s.getAttribute('aria-valuemin'), s.getAttribute('aria-valuemax')]).toEqual(['300', '200', '400']);
    expect((document.getElementById('pane-left') as HTMLElement).style.getPropertyValue('--pane')).toBe('300px');
  });

  it('is made wider and narrower with the arrow keys, its edge moving the way of its side', () => {
    const left = pane(), right = pane();
    render(<><Pane side="left" what="changed files" pane={left}>x</Pane><Pane side="right" what="side chats" pane={right}>y</Pane></>);
    fireEvent.keyDown(splitter(), { key: 'ArrowRight' });
    fireEvent.keyDown(splitter(), { key: 'ArrowLeft', shiftKey: true });
    fireEvent.keyDown(splitter(), { key: 'Home' });
    fireEvent.keyDown(splitter(), { key: 'End' });
    expect(left.resize.mock.calls).toEqual([[316], [236], [200], [400]]);
    fireEvent.keyDown(screen.getByRole('separator', { name: 'Width of the side chats' }), { key: 'ArrowRight' });
    expect(right.resize).toHaveBeenCalledWith(284);
  });

  it('is dragged to a width within its bounds, and reset by a double click', () => {
    const p = pane();
    render(<Pane side="left" what="changed files" pane={p}>x</Pane>);
    const s = splitter();
    s.setPointerCapture = () => {};
    fireEvent.pointerDown(s, { button: 0, clientX: 100, pointerId: 1 });
    expect(document.documentElement.classList.contains('resizing')).toBe(true);
    fireEvent.pointerMove(s, { clientX: 150 });
    fireEvent.pointerMove(s, { clientX: 900 });
    fireEvent.pointerUp(s);
    fireEvent.pointerMove(s, { clientX: 120 });
    expect(p.resize.mock.calls).toEqual([[350], [400]]);
    expect(document.documentElement.classList.contains('resizing')).toBe(false);
    fireEvent.doubleClick(s);
    expect(p.reset).toHaveBeenCalled();
  });

  it("is put away from its own button or Enter on its edge, and brought back from the header's", () => {
    const p = pane();
    render(<><PaneToggle side="left" what="changed files" pane={p} /><Pane side="left" what="changed files" pane={p}>x</Pane></>);
    act(() => fireEvent.click(screen.getByRole('button', { name: 'Hide changed files' })));
    fireEvent.keyDown(splitter(), { key: 'Enter' });
    act(() => fireEvent.click(screen.getByRole('button', { name: 'Show changed files' })));
    expect(p.toggle).toHaveBeenCalledTimes(3);
    expect(document.activeElement!.id).toBe('toggle-left');
  });
});
