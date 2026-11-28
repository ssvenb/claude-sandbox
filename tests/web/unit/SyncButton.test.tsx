import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SyncButton } from '@ui/components/common/SyncButton';
import { serve } from './fixtures';

let server: ReturnType<typeof serve>;
const press = () => act(async () => { fireEvent.click(screen.getByRole('button', { name: /Update and restart/ })); });

describe('SyncButton', () => {
  beforeEach(() => {
    server = serve({ 'POST /api/server/sync': { restarting: false } });
    vi.stubGlobal('fetch', server.fetch);
    vi.stubGlobal('alert', vi.fn());
    vi.stubGlobal('confirm', vi.fn(() => true));
  });
  afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });

  it('does nothing unless you say yes', async () => {
    vi.stubGlobal('confirm', vi.fn(() => false));
    render(<SyncButton />);
    await press();
    expect(server.calls).toEqual([]);
  });

  it('says to restart the server yourself when it does not run as a service', async () => {
    render(<SyncButton />);
    await press();
    expect(server.calls.map(c => c[0])).toEqual(['POST /api/server/sync']);
    expect(alert).toHaveBeenCalledWith('Updated. This server does not run as claude-sandbox-web.service: restart it yourself.');
  });

  it('waits for the restarted server, and says where to look when it does not come back', async () => {
    server.routes['POST /api/server/sync'] = { restarting: true };
    server.routes['GET /api/state'] = new Error('down');
    vi.useFakeTimers();
    render(<SyncButton />);
    await press();
    for (let i = 0; i < 60; i++) await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(server.calls.filter(c => c[0] === 'GET /api/state')).toHaveLength(60);
    expect(alert).toHaveBeenCalledWith('The server has not come back: see journalctl --user -u claude-sandbox-web.service');
  });

  it('says why it could not update', async () => {
    server.routes['POST /api/server/sync'] = new Error('not on main');
    render(<SyncButton />);
    await press();
    expect(alert).toHaveBeenCalledWith('not on main');
  });
});
