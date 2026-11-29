import { act, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { BusyButton } from '@ui/components/common/BusyButton';

describe('BusyButton', () => {
  it('turns while what it does is not done, and cannot be pressed twice', async () => {
    let done!: () => void;
    let presses = 0;
    render(<BusyButton className="primary" onClick={() => { presses++; return new Promise<void>(r => { done = r; }); }}>Go</BusyButton>);
    const button = screen.getByRole('button', { name: 'Go' }) as HTMLButtonElement;
    act(() => fireEvent.click(button));
    expect([button.className, button.disabled]).toEqual(['primary busy', true]);
    fireEvent.click(button);
    expect(presses).toBe(1);
    await act(async () => done());
    expect([button.className, button.disabled]).toEqual(['primary', false]);
  });

});
