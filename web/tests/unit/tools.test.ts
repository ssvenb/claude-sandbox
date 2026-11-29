import { describe, expect, it } from 'vitest';
import { todoItems, verb, what } from '@ui/lib/tools';

describe('tools', () => {
  it('names a call by its title, else by what its tool does', () => {
    expect(verb({ name: 'Bash', title: 'Install the packages' })).toBe('Install the packages');
    expect(verb({ name: 'Bash' })).toBe('Run');
    expect(verb({ name: 'str_replace_editor' })).toBe('Edit');
    expect(verb({ name: 'WebSearch' })).toBe('Search the web');
  });

  it("names an MCP tool by its server and its own name, in words", () => {
    expect(verb({ name: 'mcp__github__create_pull_request' })).toBe('github: create pull request');
  });

  it('names a tool it does not know as it is called', () => {
    expect(verb({ name: 'Frobnicate' })).toBe('Frobnicate');
  });

  it('says what a call was about from the most telling of its input, on one line', () => {
    expect(what({ description: 'Lists files', command: 'ls -la\necho done' })).toBe('ls -la');
    expect(what({ file_path: '/src/a.ts', content: 'x' })).toBe('/src/a.ts');
    expect(what({ pattern: 'TODO', path: 'src' })).toBe('TODO  in src');
    expect(what({ pattern: 'TODO' })).toBe('TODO');
  });

  it('falls back to the first text of the input, and to nothing', () => {
    expect(what({ count: 3, note: '  \n', other: '  second\nthird' })).toBe('second');
    expect(what({ command: '   ', n: 1 })).toBe('');
    expect(what(undefined)).toBe('');
  });

  it("reads a todo tool's input as the steps of a plan", () => {
    expect(todoItems({ todos: [
      { content: 'Read', status: 'completed' }, { title: 'Write', status: 'in_progress' },
      { content: 'Test', status: 'pending' }, { status: 'done' },
    ] })).toEqual([
      { text: 'Read', status: 'done' }, { text: 'Write', status: 'active' }, { text: 'Test', status: 'pending' }, { text: '', status: 'done' },
    ]);
    expect(todoItems({})).toEqual([]);
  });
});
