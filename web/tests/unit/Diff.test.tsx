import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Diff } from '@ui/components/chat/Diff';

describe('Diff', () => {
  it('draws each row of the edit in the colour of its kind, an empty line as a space', () => {
    const { container } = render(<Diff before={'a\n\nb\n'} after={'a\n\nc\n'} />);
    const rows = [...container.querySelectorAll('pre.diff > span')].map(s => [s.className, s.textContent]);
    expect(rows).toEqual([['same', 'a'], ['same', ' '], ['del', 'b'], ['add', 'c']]);
  });
});
