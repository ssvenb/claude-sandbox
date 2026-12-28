// The stand-in's page part: a button with the session's buttons, and the page it opens.
import type { PluginUI } from '@ui/plugins';

export default {
  useChat(session) {
    if (!session) return {};
    return { actions: <button aria-label="A plugin" title="A plugin">A</button> };
  },
} satisfies PluginUI;
