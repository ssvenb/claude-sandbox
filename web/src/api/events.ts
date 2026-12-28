// A chat session's events, as /api/sessions/<id>/events sends them: a snapshot of everything so
// far, then one event at a time (src/services/sandbox/container/chat-wire.mjs speaks them, the session daemon, src/services/sandbox/host/sessions.py, adds a few).
import type { Picture, Session, SessionStatus } from './types';

export interface Model {
  id: string;
  name: string;
  description?: string;
  /** The reasoning efforts it runs at, where the agent lists them per model (Copilot). */
  efforts?: string[];
}
export interface Command {
  name: string;
  description?: string;
  hint?: string;
}
/** What the agent said about itself once it was ready. */
export interface AgentInfo {
  agent?: string;
  model?: string;
  effort?: string;
  /** What the composer offers to pick (WEB-213, WEB-214). */
  models?: Model[];
  efforts?: string[];
  commands?: Command[];
  /** It can be asked about the conversation beside it (side chats). */
  sides?: boolean;
}

export interface PlanItem {
  text: string;
  status: 'pending' | 'active' | 'done';
}
export interface BackgroundTask {
  id: string;
  kind?: string;
  text?: string;
  note?: string;
}

export interface QuestionOption {
  label: string;
  description?: string;
}
export interface Question {
  question: string;
  header?: string;
  multi?: boolean;
  plan?: string;
  options: QuestionOption[];
}
export type Answers = Record<string, string> | null;

export type ToolInput = Record<string, unknown>;

export interface AskEvent {
  type: 'ask';
  id: string;
  questions: Question[];
  done?: boolean;
  answers?: Answers;
}

/** A side chat as the server keeps it: a conversation of its own about the session's. */
export interface SideChat {
  id: string;
  title: string;
  state: SessionStatus;
  events: ChatEvent[];
}

/** An event with `side` is of that side chat, not of the session's conversation. */
export type ChatEvent = { side?: string } & (
  | { type: 'boot'; text: string }
  | { type: 'hello'; agent: string }
  | ({ type: 'ready' } & AgentInfo)
  | { type: 'user'; text: string; id?: string; images?: Picture[]; files?: string[]; queued?: boolean; undelivered?: boolean; nonce?: string }
  /** The agent has the user's message `id`, which was `queued` until then; the session ended without its having it. */
  | { type: 'sent' | 'undelivered'; id: string }
  | { type: 'text' | 'delta'; id: string; kind?: 'text' | 'thinking'; text: string; parent?: string }
  | { type: 'tool'; id: string; name?: string; title?: string; input?: ToolInput; parent?: string; done?: boolean; output?: unknown; error?: boolean; partial?: boolean }
  | { type: 'result'; id: string; output?: unknown; error?: boolean; done?: boolean; partial?: boolean }
  | { type: 'progress'; id: string; seconds?: number; text?: string }
  /** The tool call `id` waits on a task (a shell command, a subagent): it can go to the background, or be stopped. */
  | { type: 'foreground'; id: string; task: string }
  | AskEvent
  | { type: 'asked'; id: string }
  | { type: 'turn'; duration?: number; cost?: number; context?: { used: number; max: number }; error?: string }
  | { type: 'notice'; level?: string; text: string }
  | { type: 'status'; state: SessionStatus }
  | { type: 'model'; id: string }
  | { type: 'effort'; level: string }
  | { type: 'todos'; items: PlanItem[] | null }
  | { type: 'tasks'; items?: BackgroundTask[] }
  | { type: 'side-closed' }
  | { type: 'exit'; code: number });

export interface Snapshot {
  type: 'snapshot';
  events: ChatEvent[];
  info: AgentInfo;
  todos: PlanItem[] | null;
  tasks?: BackgroundTask[];
  sides?: SideChat[];
  ready: boolean;
  status: SessionStatus;
  session: Session;
}

export type StreamMessage = Snapshot | ChatEvent;
