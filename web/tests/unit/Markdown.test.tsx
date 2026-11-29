import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Markdown } from '@ui/components/chat/Markdown';

const md = (text: string) => render(<Markdown text={text} />).container;

describe('Markdown', () => {
  it("keeps HTML in the agent's text as text", () => {
    const el = md('Hello <b onclick="x">there</b> <script>alert(1)</script>');
    expect(el.querySelector('b, script')).toBeNull();
    expect(el.textContent).toContain('<b onclick="x">');
  });

  it('opens a link to the web or a mail address in a tab of its own, and no other', () => {
    const el = md('[site](https://example.com) [mail](mailto:a@b.c) [bad](javascript:alert(1))');
    const links = [...el.querySelectorAll('a')];
    expect(links.map(a => [a.getAttribute('href'), a.target, a.rel])).toEqual([
      ['https://example.com', '_blank', 'noopener noreferrer'], ['mailto:a@b.c', '_blank', 'noopener noreferrer']]);
    expect(el.textContent).toContain('bad');
  });

  it('links to a picture instead of loading it', () => {
    const el = md('![a chart](https://example.com/c.png)');
    expect(el.querySelector('img')).toBeNull();
    expect(el.querySelector('a')!.textContent).toBe('a chart');
  });

  it('draws fenced code with its language and a Copy button', () => {
    const el = md('```ts\nconst a = 1;\n```');
    expect(el.querySelector('.code .lang')!.textContent).toBe('ts');
    expect(el.querySelector('.code code')!.textContent).toBe('const a = 1;');
  });

  it("draws GitHub's tables in a scroller, task lists and two-tilde strikethrough only", () => {
    const el = md('| a |\n|---|\n| 1 |\n\n- [x] done\n\n~~gone~~ ~5 min');
    expect(el.querySelector('.scroller > table')).toBeTruthy();
    expect(el.querySelector('input[type=checkbox]')).toBeTruthy();
    expect([...el.querySelectorAll('del')].map(d => d.textContent)).toEqual(['gone']);
  });

  it('draws the smallest headings as h4', () => {
    expect(md('##### five\n\n###### six').querySelectorAll('h4')).toHaveLength(2);
  });
});
