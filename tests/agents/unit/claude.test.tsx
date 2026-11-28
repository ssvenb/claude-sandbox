import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import ui from '../../../agents/claude/web/index';
import { serve } from '../../web/unit/fixtures';

describe('claude', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', serve({ 'GET /api/agents/claude/sign-in-status': { signedIn: true } }).fetch);
    vi.spyOn(window, 'open').mockReturnValue(null);
    // jsdom's dialogs neither open nor close.
    HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.open = true; };
    HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.open = false; };
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("puts signing in to Claude in the dashboard's menu, closing the menu as it starts", () => {
    const close = vi.fn();
    const Menu = ui.Menu!;
    render(<Menu close={close} />);
    fireEvent.click(screen.getByRole('button', { name: 'Sign in to Claude' }));
    expect(close).toHaveBeenCalled();
    expect(window.open).toHaveBeenCalledWith('/api/agents/claude/sign-in', '_blank');
  });
});
