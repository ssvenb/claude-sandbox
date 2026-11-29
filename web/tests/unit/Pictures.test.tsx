import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ImageTray, SentImages } from '@ui/components/common/Pictures';
import type { PastedImages } from '@ui/hooks/usePastedImages';

const png = { type: 'image/png', data: 'eA==' }, txt = { type: 'text/plain', name: 'notes.txt', data: 'eQ==' };

describe('ImageTray', () => {
  it('shows pictures as pictures and files by name, each taken out by its button', () => {
    const pictures = { held: [png, txt], drop: vi.fn() } as unknown as PastedImages;
    const onRemoved = vi.fn();
    render(<ImageTray pictures={pictures} onRemoved={onRemoved} />);
    expect(screen.getByRole('img').getAttribute('src')).toBe('data:image/png;base64,eA==');
    expect(screen.getByText('notes.txt')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Remove file' }));
    expect(pictures.drop).toHaveBeenCalledWith(txt);
    expect(onRemoved).toHaveBeenCalled();
  });
});

describe('SentImages', () => {
  it("shows a message's pictures, only real ones, and its files' names", () => {
    render(<SentImages images={[png, { type: 'image/svg+xml', data: 'eA==' }, { type: 'image/png', data: '"><script>' }]} files={['a.txt']} />);
    expect(screen.getAllByRole('img')).toHaveLength(1);
    expect(screen.getByText('a.txt')).toBeTruthy();
  });
});
