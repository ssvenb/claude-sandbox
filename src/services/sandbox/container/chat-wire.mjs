// What every agent's chat bridge (agents/<name>/chat.mjs) shares: the wire between the bridge, in
// the container, and the sandbox service's session daemon (src/services/sandbox/host) on the host.
// It is the container's own stdio (`docker run -i`):
//
//   bridge → host   one JSON object per line on stdout, each line led by an ASCII record separator
//                   (RS, 0x1e). Anything else on stdout is boot output, which the host shows as such.
//   host → bridge   one JSON object per line on stdin.
//
// The events are the same for every agent, so the page that draws them knows none of them:
//
//   hello      {agent, confirms: true}           the bridge runs; its SDK is starting the agent. It confirms
//                                                the lines it is sent (emit() says so for every agent)
//   got        {n}                               it has every line up to that number (commands() says so)
//   ready      {agent, version, model, effort, commands: [{name, description, hint}],
//               models: [{id, name, description, efforts?}], efforts: [..]}   what it offers to pick
//                                                (the composer's dropdowns); a model's own `efforts`,
//                                                where it has them, are the ones it runs at
//   user       {text, images: [{type, data}]}    a message of the user's, replayed from a resumed run
//   text       {id, text, kind, parent}          a whole block; kind is "text" or "thinking"
//   delta      {id, text, kind, parent}          more of that block, as it streams
//   tool       {id, name, input, parent}         a tool call (sent again once its input is complete)
//   result     {id, output, error}               what the tool returned
//   status     {state}                           working, idle or question
//   turn       {cost, duration, context: {used, max}, error}   a turn ended
//   ask        {id, questions: [{question, header, multi, options: [{label, description}]}]}
//   asked      {id}                              that question is settled
//   todos      {items: [{text, status}]}         the agent's plan; status is pending, active or done
//   tasks      {items: [{id, kind, text, note}]} what runs in the background right now, all of it
//                                                each time (a bridge whose agent has none sends none)
//   model      {id}, effort {level}              what the next turn runs on (a role picks the model a
//                                                run starts on, SET-77; start_session the effort, ORC-84;
//                                                the composer either, for its session alone, WEB-216)
//   notice     {level, text}                     info, warning or error
//
// A bridge whose agent can be asked about the run's conversation beside it says so (`sides: true` in
// `ready`). A side chat's events are the ones above (text, delta, tool, result, turn, notice, status,
// and user on a resumed run), each with `side: <id>`: the id the host gave the chat, digits. Its
// commands: side {id, text} asks it (the first one starts it), side {id, close: true} ends it and
// forgets it, interrupt {side: <id>} stops its turn.
//
// and the commands: prompt {text, images: [{type, data}], files: [{name, data}]}, interrupt {}, answer {id, answers |
// cancel}, model {id} and effort {level} (a pick in the composer, start_session's effort, or what a
// resumed run last ran with: one the agent does not offer is a warning `notice`, and a `model` or
// nothing saying what it stays on), task {id} (stop that background task). An image is its
// media type and its bytes in base64; a file, its name and its bytes in base64.
//
// Each line the host sends has a number, `n`, from 1 in each session (SBX-44): it sends one again until it is
// confirmed, so whatever goes on in between, commands() hands each on once and in order. One that the host could not keep (an interrupt while its disk
// is full) comes once, without a number. A numbered line begins with
// {"n": "<SHA-256, in hex, of what follows the comma and the space>", and has its number last, which JSON.parse() takes: one that came
// with a piece twice, missing or in another's place is told by it though it can be read.
import { createHash } from 'node:crypto';
import { createInterface } from 'node:readline';

export const emit = event =>
  process.stdout.write('\x1e' + JSON.stringify(event.type === 'hello' ? { ...event, confirms: true } : event) + '\n');

// Tool output can be megabytes (a log, a minified file): the page gets its head and its tail.
export function clip(text, max = 16000) {
  text = String(text ?? '');
  if (text.length <= max) return text;
  const half = max >> 1;
  return `${text.slice(0, half)}\n… ${text.length - max} characters left out …\n${text.slice(-half)}`;
}

// The pictures pasted into a prompt: only what is one, by its type and its bytes.
export const images = command => (Array.isArray(command.images) ? command.images : []).filter(p =>
  p && /^image\/(png|jpeg|gif|webp)$/.test(p.type) && typeof p.data === 'string' && /^[A-Za-z0-9+/]+=*$/.test(p.data))
  .map(p => ({ type: p.type, data: p.data }));

// The files attached to a prompt, saved in the sandbox: the prompt's text, with where they are said
// at its end. A name is only its last part, so nothing lands outside the folder made for them.
export async function attach(command) {
  const files = (Array.isArray(command.files) ? command.files : []).filter(f =>
    f && typeof f.name === 'string' && typeof f.data === 'string' && /^[A-Za-z0-9+/]*=*$/.test(f.data));
  if (!files.length) return command.text;
  const { mkdtempSync, writeFileSync } = await import('node:fs');
  const { tmpdir } = await import('node:os');
  const { basename, join } = await import('node:path');
  const dir = mkdtempSync(join(tmpdir(), 'uploads-'));
  const paths = files.map((f, i) => {
    const name = basename(f.name.replace(/\\/g, '/')).replace(/^\.+$/, '') || `file-${i + 1}`;
    const path = join(dir, `${i + 1}-${name}`);  // numbered: two files of one name both stay
    writeFileSync(path, Buffer.from(f.data, 'base64'));
    return path;
  });
  return `${command.text}${command.text.trim() ? '\n\n' : ''}Attached files:\n${paths.map(p => `- ${p}`).join('\n')}`;
}

// Whether a line with a number came as it was sent.
const DIGEST = /^\{"n": "([0-9a-f]{64})", /;
export const whole = line => {
  const digest = DIGEST.exec(line);
  return !digest || createHash('sha256').update(line.slice(digest[0].length)).digest('hex') === digest[1];
};

// Calls `handle` with each command the host sends; resolves when the host hangs up. Of the lines with a
// number only the one after the last it took: one it has is confirmed again, one that comes too early
// or came damaged answered with the last it has, for the host to send what is missing. One cut short is
// no JSON: it is sent again too.
export function commands(handle) {
  let last = 0;
  return new Promise(resolve => {
    const lines = createInterface({ input: process.stdin });
    lines.on('line', line => {
      let command;
      try { command = JSON.parse(line); } catch { return; }
      if (!command || typeof command !== 'object') return;
      if (command.n !== undefined) {
        const next = command.n === last + 1 && whole(line);
        if (next) last = command.n;
        emit({ type: 'got', n: last });
        if (!next) return;
      }
      Promise.resolve().then(() => handle(command)).catch(e => emit({ type: 'notice', level: 'error', text: String(e?.message || e) }));
    });
    lines.on('close', resolve);
  });
}

// Questions wait here until the host answers them (or the agent stops waiting).
export function questions() {
  const open = new Map();
  let next = 0;
  return {
    ask(questions, signal) {
      const id = 'q' + ++next;
      emit({ type: 'ask', id, questions });
      emit({ type: 'status', state: 'question' });
      return new Promise(resolve => {
        const settle = answer => {
          if (!open.delete(id)) return;
          emit({ type: 'asked', id });
          emit({ type: 'status', state: 'working' });
          resolve(answer);
        };
        open.set(id, settle);
        signal?.addEventListener('abort', () => settle(null));
      });
    },
    answer(command) {
      open.get(command.id)?.(command.cancel ? null : command.answers || {});
    },
    drop() {
      for (const settle of [...open.values()]) settle(null);
    },
  };
}
