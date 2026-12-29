// A chat session, live: its conversation as its events left it (lib/transcript.ts), fed from the
// server's WebSocket; the session itself as the server lists it; and everything its page can do to it.
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react';
import { message } from '../api/client';
import type { Answers, StreamMessage } from '../api/events';
import * as server from '../api/sessions';
import type { Item, Picture, RoleInfo, Upload } from '../api/types';
import { resumeOf, startedBy } from '../lib/session';
import { runItems } from '../lib/items';
import { notify } from '../lib/notices';
import { deleteAfterAsking, stopAfterAsking } from '../lib/sessionActions';
import { announceDeleted, onSessionDeleted, sessionTab } from '../lib/tabs';
import { Transcript } from '../lib/transcript';
import { LEAVE } from '../plugins';
import { useEventStream } from './useEventStream';
import { VIEW_EVERY } from './useDashboard';
import { usePolling } from './usePolling';

export interface ChatSession {
  /** The conversation. It changes in place: `version` goes up whenever it did. */
  transcript: Transcript;
  version: number;
  /** What the project's plugins list of this run (its pull request, on the branch it works on: SET-82). */
  items: Item[];
  /** The roles there are, to name the one the session runs as. */
  roles: RoleInfo[];
  /** Which orchestrator started the session, in words; "" for none. */
  startedBy: string;
  /** The session is no longer there. */
  gone: boolean;
  /** An interrupt is on its way. */
  halting: boolean;
  stop: () => Promise<void>;
  remove: () => Promise<void>;
  /** Starts the run again, in this tab. */
  resume: () => Promise<void>;
  interrupt: () => Promise<void>;
  answer: (ask: string, reply: { answers: Answers } | { cancel: true }) => void;
  /** Sends a message: in the column at once, marked there if it could not be sent. */
  send: (text: string, images: Picture[], files: Upload[]) => void;
  /** Sends again a message that could not be sent. */
  resend: (nonce: string) => void;
  /** Takes back a message that could not be sent: what it said and carried, to write again. */
  unsend: (nonce: string) => Outgoing | null;
  background: (call: string) => Promise<unknown>;
  /** Picks the model or the effort the agent runs on from its next turn: shown at once, taken back
   *  (and said why) when the server refuses it. */
  choose: (what: 'model' | 'effort', value: string) => void;
  stopTask: (task: string) => Promise<unknown>;
  /** Asks in a side chat (a new one for null) and says which it was; throws when it could not be sent. */
  askSide: (side: string | null, text: string) => Promise<string>;
  closeSide: (side: string) => void;
  interruptSide: (side: string) => void;
}

/** A message as the page sends it. */
export interface Outgoing { text: string; images: Picture[]; files: Upload[] }

const nonce = () => crypto.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(36).slice(2)}`;

export function useChatSession(id: string): ChatSession {
  const [transcript] = useState(() => new Transcript());
  const [version, update] = useReducer((n: number) => n + 1, 0);
  const [items, setItems] = useState<Item[]>([]);
  const [roles, setRoles] = useState<RoleInfo[]>([]);
  const [by, setBy] = useState('');
  const [gone, setGone] = useState(false);
  const [halting, setHalting] = useState(false);
  const described = useRef(false);
  const outbox = useRef(new Map<string, Outgoing>());  // what was sent and not yet taken, to send again
  const resuming = useRef(false);  // its run resumed: the new session replaces this one, and this tab reloads on it

  const leave = useCallback(() => {
    dispatchEvent(new Event(LEAVE));
    window.close();
  }, []);

  // The server has no such session: it is gone and so is this tab, unless it goes on to the resumed one.
  const notThere = useCallback(() => {
    if (resuming.current) return;
    setGone(true);
    leave();
  }, [leave]);

  // The session as the server lists it now; no longer listed, it is gone and so is this tab.
  const poll = useCallback(async () => {
    const state = await server.getState().catch(() => null);
    if (!state) return;  // it cannot be asked: that says nothing of the session
    setRoles(state.roles);
    const s = state.sessions.find(s => s.id === id);
    if (s) {
      transcript.session = s;
      setBy(startedBy(s, state.sessions));
    }
    else notThere();
    update();
  }, [id, transcript, notThere]);

  const describe = useCallback(async () => {
    const session = transcript.session;
    if (!session?.run_id || !session.project) return;  // a project group's has no plugins
    const said = await server.getProject(session.project).catch(() => null);
    if (!said) return;
    described.current = true;
    setItems(runItems({ ...said, lists: said.lists ?? [] }, session.run_id, session.branch));
  }, [transcript]);

  const closeStream = useEventStream(server.eventsUrl(id), {
    onMessage: data => {
      const e = JSON.parse(data) as StreamMessage;
      if (e.type === 'snapshot') {
        transcript.restore(e);
        if (!described.current) void describe();
      } else transcript.handle(e);
      update();
      // Nothing more will come: the tab says that the session has ended, or the server does.
      if (transcript.over !== null || (e.type === 'snapshot' && e.session.exit !== null)) closeStream();
    },
    onNotThere: notThere,
  });
  useEffect(() => { if (gone) closeStream(); }, [gone, closeStream]);
  // The roles at once, not only at the first poll: the header names the session's from the start,
  // and the orchestrator that started it.
  useEffect(() => {
    server.getState().then(state => {
      setRoles(state.roles);
      const s = state.sessions.find(s => s.id === id);
      if (s) setBy(startedBy(s, state.sessions));
    }, () => {});
  }, [id]);
  usePolling(poll, 3000);
  usePolling(describe, VIEW_EVERY);

  // Deleted from another page (the dashboard): this tab goes with it.
  useEffect(() => onSessionDeleted(s => { if (s.id === id) leave(); }), [id, leave]);

  const interrupt = useCallback(async () => {
    setHalting(true);
    await server.interruptSession(id).catch(e => notify(message(e)));
    setHalting(false);
  }, [id]);

  // A message to the server, under its nonce: taken, or marked as not sent.
  const deliver = useCallback((n: string) => {
    const out = outbox.current.get(n);
    if (!out) return;
    const { text, images, files } = out;
    server.sendPrompt(id, text, images.length ? images : undefined, files.length ? files : undefined, n).then(
      () => { outbox.current.delete(n); },
      e => { transcript.sendFailed(n, message(e)); update(); });
  }, [id, transcript]);

  const actions = useMemo(() => ({
    stop: async () => {
      if (transcript.session && await stopAfterAsking(transcript.session, 'Stop this session?')) await poll();
    },
    remove: async () => {
      const session = transcript.session;
      if (!session) return;
      if (!await deleteAfterAsking(session)) return;
      announceDeleted(session);
      leave();
      await poll();  // still here: this tab was not opened by the dashboard, so it may not close itself
    },
    resume: async () => {
      const session = transcript.session;
      if (!session?.run_id) return;
      resuming.current = true;
      try {
        const s = await server.startSession(resumeOf(session));
        window.name = sessionTab(s.id);
        location.hash = s.id;
        location.reload();
      } catch (e) {
        resuming.current = false;
        notify(message(e));
      }
    },
    answer: (ask: string, reply: { answers: Answers } | { cancel: true }) => {
      transcript.answered(ask, 'cancel' in reply ? null : reply.answers);
      update();
      server.sendAnswer(id, ask, reply).catch(e => notify(message(e)));
    },
    send: (text: string, images: Picture[], files: Upload[]) => {
      const n = nonce();
      outbox.current.set(n, { text, images, files });
      transcript.outgoing(n, text, images, files.map(f => f.name));
      update();
      deliver(n);
    },
    resend: (n: string) => {
      transcript.sendFailed(n, null);
      update();
      deliver(n);
    },
    unsend: (n: string) => {
      const out = outbox.current.get(n);
      if (!out) return null;
      outbox.current.delete(n);
      transcript.unsend(n);
      update();
      return out;
    },
    background: (call: string) => server.backgroundTask(id, call),
    choose: (what: 'model' | 'effort', value: string) => {
      transcript.chosen[what] = value;
      update();
      (what === 'model' ? server.chooseModel : server.chooseEffort)(id, value).catch(e => {
        delete transcript.chosen[what];
        update();
        notify(message(e));
      });
    },
    stopTask: (task: string) => server.stopTask(id, task),
    askSide: (side: string | null, text: string) => server.askSide(id, side, text),
    closeSide: (side: string) => void server.closeSide(id, side).catch(e => notify(message(e))),
    interruptSide: (side: string) => void server.interruptSession(id, side).catch(e => notify(message(e))),
  }), [id, transcript, poll, leave, deliver]);

  return { transcript, version, items, roles, startedBy: by, gone, halting, interrupt, ...actions };
}
