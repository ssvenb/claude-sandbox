import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SyncRow } from '@ui/components/common/SyncButton';
import { serve } from './fixtures';
import { answering } from './notices';

let server: ReturnType<typeof serve>;
let asked: string[];
const press = () => act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Update and restart' })); });

describe('SyncRow', () => {
  beforeEach(() => {
    server = serve({ 'POST /api/server/sync': { restarting: false, failed: [] } });
    vi.stubGlobal('fetch', server.fetch);
    vi.stubGlobal('alert', vi.fn());
    ({ asked } = answering(true));
  });
  afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });

  it('does nothing unless you say yes, asked in the page', async () => {
    const confirm = vi.fn();
    vi.stubGlobal('confirm', confirm);
    ({ asked } = answering(false));
    render(<SyncRow />);
    await press();
    expect(asked).toEqual(["Update: pull main, run install.sh, restart the drivers' units and the server?\nSessions keep running: the restarted server takes them back."]);
    expect(confirm).not.toHaveBeenCalled();
    expect(server.calls).toEqual([]);
  });

  it('says to restart the server yourself when it does not run as a service', async () => {
    render(<SyncRow />);
    await press();
    expect(server.calls.map(c => c[0])).toEqual(['POST /api/server/sync']);
    expect(alert).toHaveBeenCalledWith('Updated. This server does not run in a unit a driver declares, or cannot tell which: restart it yourself.');
  });

  it('WEB-238: names the units it did not restart where the server does not restart itself either', async () => {
    server.routes['POST /api/server/sync'] = { restarting: false, failed: [
      { unit: 'a.service', message: 'not restarted: could not tell which unit this server runs in' }] };
    render(<SyncRow />);
    await press();
    const said = vi.mocked(alert).mock.calls[0][0] as string;
    expect(said).toMatch(/^The update was not applied in full/);
    expect(said).toContain('a.service: not restarted: could not tell which unit this server runs in');
    expect(said).toMatch(/restart it yourself\.$/);
    expect(said).not.toMatch(/Updated/);
  });

  it('waits for the restarted server, and says where to look when it does not come back', async () => {
    server.routes['POST /api/server/sync'] = { restarting: true, failed: [] };
    server.routes['GET /api/state'] = new Error('down');
    vi.useFakeTimers();
    render(<SyncRow />);
    await press();
    for (let i = 0; i < 60; i++) await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(server.calls.filter(c => c[0] === 'GET /api/state')).toHaveLength(60);
    expect(alert).toHaveBeenCalledWith('The server has not come back: see journalctl --user -u claude-sandbox-web.service');
  });

  it('waits for the restarted server and reloads, saying nothing more when every unit restarted', async () => {
    server.routes['POST /api/server/sync'] = { restarting: true, failed: [] };
    server.routes['GET /api/state'] = { sessions: [] };
    const reload = vi.fn();
    vi.stubGlobal('location', { reload });
    vi.useFakeTimers();
    render(<SyncRow />);
    await press();
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(reload).toHaveBeenCalled();
    expect(alert).not.toHaveBeenCalled();
  });

  it('WEB-238, WEB-239: says the update was not applied in full, naming each unit and what systemd said, and still waits for the restarted server', async () => {
    server.routes['POST /api/server/sync'] = { restarting: true, failed: [
      { unit: 'claude-sandbox-orchestrator.service', message: 'Failed to restart claude-sandbox-orchestrator.service: Access denied' },
      { unit: 'b.service', message: 'Job for b.service failed.' }] };
    server.routes['GET /api/state'] = { sessions: [] };
    const reload = vi.fn();
    vi.stubGlobal('location', { reload });
    vi.useFakeTimers();
    render(<SyncRow />);
    await press();
    expect(alert).toHaveBeenCalledTimes(1);
    const said = vi.mocked(alert).mock.calls[0][0] as string;
    expect(said).toMatch(/^The update was not applied in full/);
    expect(said).toContain('claude-sandbox-orchestrator.service: Failed to restart claude-sandbox-orchestrator.service: Access denied');
    expect(said).toContain('b.service: Job for b.service failed.');
    expect(said).not.toMatch(/Updated/);
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(reload).toHaveBeenCalled();
  });

  it('says why it could not update', async () => {
    server.routes['POST /api/server/sync'] = new Error('not on main');
    render(<SyncRow />);
    await press();
    expect(alert).toHaveBeenCalledWith('not on main');
  });
});
