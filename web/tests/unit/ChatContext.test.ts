import { renderHook } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { useChatActions } from '@ui/components/chat/ChatContext';

describe('ChatContext', () => {
  it("is used only inside a chat", () => {
    expect(() => renderHook(() => useChatActions())).toThrow('not inside a chat');
  });
});
