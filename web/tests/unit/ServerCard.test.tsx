import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { getServer } from '@ui/api/sessions';
import { ServerCard } from '@ui/components/settings/ServerCard';

vi.mock('@ui/api/sessions', async real => ({ ...await real(), getServer: vi.fn() }));

describe('ServerCard', () => {
  beforeEach(() => void vi.mocked(getServer).mockReset());

  it('shows the commit the web UI runs, the commands that update it to copy, and no other button (WEB-335)', async () => {
    vi.mocked(getServer).mockResolvedValue({ commit: '0123456789ab', update: ['git pull', './install.sh --port 9123'] });
    const { container } = render(<ServerCard query="" />);
    expect(await screen.findByText('0123456789ab')).toBeTruthy();
    expect(container.querySelector('pre')!.textContent).toBe('git pull\n./install.sh --port 9123');
    expect(screen.getAllByRole('button').map(b => b.getAttribute('aria-label') ?? b.textContent)).toEqual(['About Server', 'Copy']);
    expect(container.querySelector('.update p')!.textContent).toContain('the flags it was last');  // INST-161
  });

  it('says why where the server does not answer', async () => {
    vi.mocked(getServer).mockRejectedValue(new Error('gone'));
    render(<ServerCard query="" />);
    expect((await screen.findByRole('alert')).textContent).toBe('gone');
  });
});
