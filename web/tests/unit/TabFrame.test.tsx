import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { TabFrame } from '@ui/components/chat/TabFrame';
import { session } from '@testing/fixtures';

describe('TabFrame', () => {
  it("names the session's title and project, and what the tab shows, above it (WEB-283, WEB-287)", () => {
    render(<TabFrame session={session({ project: '/p/proj' })} title="Fix the login" gone={false} what="Changed files"><p>inside</p></TabFrame>);
    expect(screen.getByRole('banner').textContent).toContain('Fix the login');
    expect(screen.getByRole('banner').textContent).toContain('Changed files / proj / 0a1b2c');
    expect(screen.getByText('inside')).toBeTruthy();
  });

  it('says there is no such session as the chat does, and shows nothing of it (WEB-285)', () => {
    const { container } = render(<TabFrame session={null} title="" gone what="Side chats"><p>inside</p></TabFrame>);
    expect(container.querySelector('#gone')!.hasAttribute('hidden')).toBe(false);
    expect(container.querySelector('#gone')!.textContent).toContain('Session gone');
    expect(screen.queryByText('inside')).toBeNull();
    expect(screen.getByRole('banner').textContent).toContain('No session');
  });

  it('shows nothing of it before the session is known', () => {
    render(<TabFrame session={null} title="" gone={false} what="x"><p>inside</p></TabFrame>);
    expect(screen.queryByText('inside')).toBeNull();
  });
});
