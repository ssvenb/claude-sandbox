import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { Question as Q } from '@ui/api/events';
import { Question } from '@ui/components/chat/Question';
import type { AskRecord } from '@ui/lib/transcript';
import { inChat } from './chat';

const ask = (questions: Q[], over: Partial<AskRecord> = {}): AskRecord =>
  ({ kind: 'ask', key: 1, v: 0, up: null, e: { type: 'ask', id: 'q1', questions }, settled: false, ...over });
const which: Q = { question: 'Which?', options: [{ label: 'A', description: 'the first' }, { label: 'B' }] };
const many: Q = { question: 'What else?', multi: true, options: [{ label: 'X' }, { label: 'Y' }] };
const button = (name: string) => screen.getByRole('button', { name: new RegExp('^' + name) });
const own = (k = 0) => screen.getAllByRole('textbox', { name: 'Your own answer' })[k]!;

describe('Question', () => {
  it('answers one question of one choice on the click', () => {
    const { actions } = inChat(<Question ask={ask([which])} />);
    fireEvent.click(button('A'));
    expect(actions.answer).toHaveBeenCalledWith('q1', { answers: { 'Which?': 'A' } });
    expect(button('B')).toHaveProperty('disabled', true);
    expect(screen.queryByRole('button', { name: 'Send answers' })).toBeNull();
  });

  it('answers in your own words on Enter', () => {
    const { actions } = inChat(<Question ask={ask([which])} />);
    fireEvent.change(own(), { target: { value: 'Neither' } });
    fireEvent.keyDown(own(), { key: 'Enter' });
    expect(actions.answer).toHaveBeenCalledWith('q1', { answers: { 'Which?': 'Neither' } });
  });

  it('collects the answers to several questions, a choice each or several, and your own words, and sends them together', () => {
    const { actions } = inChat(<Question ask={ask([which, many])} />);
    fireEvent.click(button('A'));
    fireEvent.click(button('B'));
    fireEvent.click(button('X'));
    fireEvent.click(button('Y'));
    fireEvent.click(button('X'));
    fireEvent.change(own(1), { target: { value: 'Z' } });
    expect(button('B').getAttribute('aria-pressed')).toBe('true');
    expect(button('A').getAttribute('aria-pressed')).toBe('false');
    expect(actions.answer).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Send answers' }));
    expect(actions.answer).toHaveBeenCalledWith('q1', { answers: { 'Which?': 'B', 'What else?': 'Y, Z' } });
  });

  it('is dismissed', () => {
    const { actions } = inChat(<Question ask={ask([which])} />);
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }));
    expect(actions.answer).toHaveBeenCalledWith('q1', { cancel: true });
  });

  it('shows what was answered once it is settled, or that it was dismissed', () => {
    const { container, again } = inChat(<Question ask={ask([which, many], { settled: true, answers: { 'Which?': 'A' } })} />);
    expect([...container.querySelectorAll('.settled > div')].map(d => d.textContent)).toEqual(['Which? A', 'What else? ']);
    again(<Question ask={ask([which], { settled: true, answers: null })} />);
    expect(container.textContent).toBe('Which? Dismissed');
  });
});
