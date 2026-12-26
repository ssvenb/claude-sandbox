import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { CodeBlock } from '@ui/components/chat/CodeBlock';

describe('CodeBlock', () => {
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

  it('copies its code, and says so for a moment', async () => {
    const writeText = vi.fn(async () => {});
    vi.stubGlobal('navigator', { clipboard: { writeText } });
    vi.useFakeTimers();
    render(<CodeBlock text="ls" lang="" />);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Copy' })); });
    expect(writeText).toHaveBeenCalledWith('ls');
    expect(screen.getByRole('button').textContent).toBe('Copied');
    act(() => vi.advanceTimersByTime(1200));
    expect(screen.getByRole('button').textContent).toBe('Copy');
  });

  it('does not say it copied where that failed', async () => {
    vi.stubGlobal('navigator', {});
    document.execCommand = vi.fn(() => false);
    render(<CodeBlock text="ls" lang="" />);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Copy' })); });
    expect(document.execCommand).toHaveBeenCalledWith('copy');
    expect(screen.getByRole('button').textContent).toBe('Copy');
  });

  it('names its language when it has one', () => {
    const { container } = render(<CodeBlock text="x" lang="py" />);
    expect(container.querySelector('.lang')!.textContent).toBe('py');
  });
});
