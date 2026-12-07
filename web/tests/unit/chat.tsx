// A chat's parts, drawn on their own: what they can do to the session stood in for.
import { render } from '@testing-library/react';
import type { ReactNode } from 'react';
import { vi } from 'vitest';
import { ChatContext } from '@ui/components/chat/ChatContext';

export function inChat(ui: ReactNode, more: { project?: string; branch?: string } = {}) {
  const actions = {
    ...more,
    answer: vi.fn(), resume: vi.fn(async () => {}), stopTask: vi.fn(async (_task: string): Promise<unknown> => ({})),
    background: vi.fn(async (_call: string): Promise<unknown> => ({})), resend: vi.fn(), edit: vi.fn(),
  };
  const drawn = render(<ChatContext value={actions}>{ui}</ChatContext>);
  return { ...drawn, actions, again: (next: ReactNode) => drawn.rerender(<ChatContext value={actions}>{next}</ChatContext>) };
}
