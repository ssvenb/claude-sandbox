import { fireEvent, render, screen } from '@testing-library/react';
import { useRef, useState } from 'react';
import { describe, expect, it } from 'vitest';
import { useFocusNew } from '@ui/components/settings/fields/useFocusNew';

function List({ first }: { first?: boolean }) {
  const box = useRef<HTMLDivElement>(null);
  const [n, setN] = useState(1);
  const focusNew = useFocusNew(box, first);
  const entries = Array.from({ length: n }, (_, k) => <div key={k}><input aria-label={`entry ${k}`} /></div>);
  const add = <button key="add" onClick={() => { focusNew(); setN(n + 1); }}>Add</button>;
  // first: the button leads and the new entry comes right after it, as the newest first
  return <div ref={box}>{first ? [add, ...entries.reverse()] : [...entries, add]}</div>;
}

describe('useFocusNew', () => {
  it('focuses the first input of the entry added next to the button, once it is drawn', () => {
    render(<List />);
    fireEvent.click(screen.getByText('Add'));
    expect(document.activeElement).toBe(screen.getByLabelText('entry 1'));
  });

  it('with the button first, focuses the entry after it', () => {
    render(<List first />);
    fireEvent.click(screen.getByText('Add'));
    expect(document.activeElement).toBe(screen.getByLabelText('entry 1'));
  });

  it('focuses nothing on a draw that added nothing', () => {
    const { rerender } = render(<List />);
    rerender(<List />);
    expect(document.activeElement).toBe(document.body);
  });
});
