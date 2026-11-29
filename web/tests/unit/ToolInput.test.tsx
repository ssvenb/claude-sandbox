import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ToolInput } from '@ui/components/chat/ToolInput';

const drawn = (input?: Record<string, unknown>) => render(<ToolInput input={input} />).container;

describe('ToolInput', () => {
  it('shows an edit as a diff', () => {
    const rows = (el: Element) => [...el.querySelectorAll('pre.diff > span')].map(s => [s.className, s.textContent]);
    expect(rows(drawn({ file_path: 'a', old_string: 'x', new_string: '' }))).toEqual([['del', 'x']]);
    expect(rows(drawn({ path: 'a', old_str: 'x', new_str: 'y' }))).toEqual([['del', 'x'], ['add', 'y']]);
  });

  it('shows a file written, a command and a prompt as they are', () => {
    expect(drawn({ file_path: 'a.txt', content: 'hello' }).querySelector('pre')!.textContent).toBe('hello');
    expect(drawn({ path: 'a.txt', file_text: 'hi' }).querySelector('pre')!.textContent).toBe('hi');
    const cmd = drawn({ command: 'ls -la', description: 'List' }).querySelector('pre')!;
    expect([cmd.className, cmd.textContent]).toEqual(['cmd', 'ls -la']);
    expect(drawn({ prompt: 'Find it' }).textContent).toBe('Find it');
  });

  it("shows a plan as its steps", () => {
    const steps = drawn({ todos: [{ content: 'Read', status: 'completed' }, { content: 'Write' }] }).querySelectorAll('ul.steps li');
    expect([...steps].map(li => [li.className, li.textContent])).toEqual([['done', '✓Read'], ['pending', '○Write']]);
  });

  it('shows any other input as JSON, and nothing for none', () => {
    expect(drawn({ n: 1 }).textContent).toBe('{\n  "n": 1\n}');
    expect(drawn({}).innerHTML).toBe('');
    expect(drawn(undefined).innerHTML).toBe('');
  });
});
