// The dashboard's parts, drawn on their own: what its buttons do stood in for.
import { render } from '@testing-library/react';
import type { ReactNode } from 'react';
import { vi } from 'vitest';
import { DashboardContext, type DashboardActions } from '@ui/components/dashboard/DashboardContext';
import type { RunRecord } from '@ui/api/types';

const stubs = () => ({
  start: vi.fn(async () => true), startItem: vi.fn(async () => {}), stop: vi.fn(async () => {}), remove: vi.fn(async () => {}), show: vi.fn(), openItem: vi.fn(),
  configure: vi.fn(async () => {}), configureSandbox: vi.fn(async () => {}),
  configureProjects: vi.fn(async () => {}), configureAgents: vi.fn(async () => {}), configureRoles: vi.fn(async () => {}), openStart: vi.fn(),
  resumeRun: vi.fn(async () => {}), runOn: vi.fn((_project: string, _branch: string | null | undefined): RunRecord | undefined => undefined),
}) satisfies DashboardActions;

export function onBoard(ui: ReactNode) {
  return onBoardWith({}, ui);
}

/** As onBoard, some of its stand-ins given. */
export function onBoardWith(given: Partial<ReturnType<typeof stubs>>, ui: ReactNode) {
  const actions = { ...stubs(), ...given };
  return { ...render(<DashboardContext value={actions}>{ui}</DashboardContext>), actions };
}
