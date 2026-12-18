// A plugin's page for a session in a tab of its own, `/page#<id>/<plugin>/<page>[/<argument>]`
// (WEB-283): what the plugin's page part draws, given the session and its tool calls (WEB-282),
// under a header naming the session. A control of the plugin's opens it (openPage).
import { useEffect, useMemo, useState } from 'react';
import { TabFrame } from '../components/chat/TabFrame';
import { useChatSession } from '../hooks/useChatSession';
import { useTabIdentity } from '../hooks/useTabIdentity';
import { titled } from '../lib/session';
import { pageOf } from '../lib/tabs';
import { PLUGINS } from '../plugins';

export default function PluginPage() {
  const at = useMemo(() => pageOf(location.hash), []);
  const chat = useChatSession(at?.id ?? '');
  const { transcript: t, gone, version } = chat;
  const session = t.session;
  const [title, setTitle] = useState('');
  const Page = PLUGINS.find(p => p.name === at?.plugin)?.pages?.[at?.page ?? ''];
  const named = session ? t.title || titled(session) : '';
  useTabIdentity(session && `${title || at?.page || 'Page'} · ${named}`, !session ? 'starting' : t.over !== null || gone ? 'unlit' : t.status);
  useEffect(() => {
    const reload = () => location.reload();
    addEventListener('hashchange', reload);
    return () => removeEventListener('hashchange', reload);
  }, []);
  const tools = useMemo(() => t.toolCalls(), [t, version]);  // (it changes in place: its version says when)

  return (
    <TabFrame session={session} title={named} gone={gone || !at} what={title || at?.page || ''}>
      {Page && session ? <Page session={session} arg={at!.arg} tools={tools} setTitle={setTitle} />
        : <p className="none">The plugin {at?.plugin} has no page {at?.page}.</p>}
    </TabFrame>
  );
}
