// The dashboard's parts, drawn on their own: what its buttons do stood in for.
import { render } from '@testing-library/react';
import type { ReactNode } from 'react';
import { vi } from 'vitest';
import { DashboardContext, type DashboardActions } from '@ui/components/dashboard/DashboardContext';

export function onBoard(ui: ReactNode) {
  const actions = {
    start: vi.fn(async () => true), startItem: vi.fn(async () => {}), stop: vi.fn(async () => {}), remove: vi.fn(async () => {}), show: vi.fn(), openItem: vi.fn(),
    configure: vi.fn(async () => {}), configureSandbox: vi.fn(async () => {}),
    configureProjects: vi.fn(async () => {}), configureAgents: vi.fn(async () => {}), configureRoles: vi.fn(async () => {}), continueOn: vi.fn(),
  } satisfies DashboardActions;
  return { ...render(<DashboardContext value={actions}>{ui}</DashboardContext>), actions };
}
