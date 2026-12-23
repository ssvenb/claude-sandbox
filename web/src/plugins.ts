// What plugins and agents draw themselves: each one's plugins/<name>/web/index.tsx or
// agents/<name>/web/index.tsx, bundled with the app at build time. The page knows none of them, only
// the places they may fill.
import type { ComponentType, ReactNode } from 'react';
import type { ToolInput } from './api/events';
import type { Session } from './api/types';
import type { ControlProps } from './components/settings/Control';

/** What a plugin adds to a session's chat page. */
export interface ChatParts {
  /** In the header, beside the session's state: always in view. */
  bar?: ReactNode;
  /** With the header's buttons, which drop into a row of their own on a phone. */
  actions?: ReactNode;
  /** Beside the chat on a desk, in the panel on its left (as wide as the reader makes it, put away
   *  from its own button, back from the header's): an `<aside className="side">`. A smaller screen
   *  shows that panel in a tab of its own (WEB-97, openPanel), from a `side-toggle` button in `bar`.
   *  Nothing is ever drawn over the chat (WEB-288): what does not fit beside it is a page (`pages`). */
  aside?: ReactNode;
}

/** A tool call of the session's, as its chat holds it (WEB-282): what went in and what came back. */
export interface ToolCall {
  /** The call's id, as the agent gave it. */
  id: string;
  name?: string;
  input?: ToolInput;
  /** What came back: '' while nothing has. */
  output: string;
  error: boolean;
  done: boolean;
}

/** What a plugin's page is drawn with, in its tab (WEB-283): the session, the argument of the
 *  control that opened it ('' for none), the session's tool calls in the conversation's order, and
 *  how to name the tab (the session's title is added to it). */
export interface PageProps {
  session: Session;
  arg: string;
  tools: ToolCall[];
  setTitle: (title: string) => void;
}

/** A plugin's page code: the default export of its web/index.tsx. */
export interface PluginUI {
  /** Controls of its own for its settings, by name: a setting naming one (`control`) is drawn by
   *  it instead of by its type's. Given what every control is (the settings form's ControlProps). */
  controls?: Record<string, ComponentType<ControlProps>>;
  /** A hook, called on every draw of a session's chat page (and of its panels' tabs): with the
   *  session (its `exit` set once it has ended) while its project enables the plugin, null while it does not, the page has no session
   *  yet, or it is gone; and the session's tool calls (WEB-282), in the conversation's order. */
  useChat?: (session: Session | null, tools: ToolCall[]) => ChatParts;
  /** Its pages, by name: each shown for a session in a browser tab of its own,
   *  `/page#<id>/<plugin>/<page>[/<argument>]`, opened by a control of its own with openPage. */
  pages?: Record<string, ComponentType<PageProps>>;
}

export { openPage, openPanel } from './lib/tabs';

/** Sent on the window when the session's page goes away with its session (stopped and deleted, or
 *  gone): what a plugin opened for it may go with it. */
export const LEAVE = 'sandbox:leave';

const found = import.meta.glob<{ default: PluginUI }>('../../plugins/*/web/index.tsx', { eager: true });

/** Every plugin that brings page code, in the order of its name. */
export const PLUGINS = Object.entries(found)
  .map(([path, m]) => ({ name: path.split('/').at(-3)!, ...m.default }))
  .sort((a, b) => a.name.localeCompare(b.name));

/** An agent's page code: the default export of its web/index.tsx. */
export interface AgentUI {
  /** What the dashboard holds all the time for it, drawing nothing until needed: asking to sign its
   *  CLI on the server in again (components/common/SignInButton's SignIn). */
  Always?: ComponentType;
  /** Its rows in the Agents settings, under its name, each a label and a control: an action such
   *  as signing its CLI on the server in (SignInRow). */
  Rows?: ComponentType[];
}

const agents = import.meta.glob<{ default: AgentUI }>('../../agents/*/web/index.tsx', { eager: true });

/** Every agent that brings page code, in the order of its name. */
export const AGENTS = Object.entries(agents)
  .map(([path, m]) => ({ name: path.split('/').at(-3)!, ...m.default }))
  .sort((a, b) => a.name.localeCompare(b.name));
