// A session's panel in a tab of its own, `/panel#<id>/<side>` (WEB-97, WEB-287): `left` what its
// project's plugins show beside the chat (the changed files), `right` its side chats, across the
// tab's whole width. The chat's tab opens it from its header's button on a smaller screen.
import { Fragment, useEffect, useMemo } from 'react';
import { ChatContext, type ChatActions } from '../components/chat/ChatContext';
import { SideChats } from '../components/chat/SideChats';
import { TabFrame } from '../components/chat/TabFrame';
import { useChatSession } from '../hooks/useChatSession';
import { useTabIdentity } from '../hooks/useTabIdentity';
import { asEnded, titled } from '../lib/session';
import { panelOf } from '../lib/tabs';
import { PLUGINS } from '../plugins';

const WHAT = { left: 'Changed files', right: 'Side chats' };

export default function Panel() {
  const { id, side } = useMemo(() => panelOf(location.hash) ?? { id: location.hash.slice(1), side: 'left' as const }, []);
  const chat = useChatSession(id);
  const { transcript: t, gone, version } = chat;
  const { session, info, ready, over } = t;
  const title = session ? t.title || titled(session) : '';
  useTabIdentity(session && `${WHAT[side]} · ${title}`, !session ? 'starting' : over !== null || gone ? 'unlit' : t.status);
  useEffect(() => {
    const reload = () => location.reload();
    addEventListener('hashchange', reload);
    return () => removeEventListener('hashchange', reload);
  }, []);

  // The plugins' hooks, as on the chat's page: every one on every draw, in the same order.
  const tools = useMemo(() => t.toolCalls(), [t, version]);  // (it changes in place: its version says when)
  const current = useMemo(() => asEnded(session, over), [session, over]);
  const parts = PLUGINS.map(p => {
    const enabled = session && !gone && session.run_plugins?.includes(p.name);
    return { name: p.name, aside: p.useChat?.(enabled ? current : null, tools).aside };
  });

  // What the side chats' entries can do to the session, as in the chat (no field here to edit a message in).
  const { answer, resume, stopTask, background, resend } = chat;
  const actions = useMemo<ChatActions>(() => ({ answer, resume, stopTask, background, resend, edit: () => {} }),
    [answer, resume, stopTask, background, resend]);

  return (
    <ChatContext value={actions}>
      <TabFrame session={session} title={title} gone={gone} what={WHAT[side]}>
        {side === 'left'
          ? parts.some(p => p.aside) ? parts.map(p => <Fragment key={p.name}>{p.aside}</Fragment>)
            : <p className="none">Nothing to show for this session's project.</p>
          : ready && !info.sides ? <p className="none">This session's agent takes no side chats.</p>
            : <SideChats sides={t.sides} ready={ready} ended={over !== null}
                onAsk={chat.askSide} onClose={chat.closeSide} onInterrupt={chat.interruptSide} />}
      </TabFrame>
    </ChatContext>
  );
}
