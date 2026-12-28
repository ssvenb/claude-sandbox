import { createContext, useContext, useEffect, useId, useRef, useState, type ReactNode } from 'react';
import { message } from '../../../api/client';
import { getSuggestions } from '../../../api/sessions';
import type { Json, JsonObject, SettingSpec } from '../../../api/types';
import type { ControlProps } from '../Control';
import { useForm } from '../FormContext';
import { isObject, type Slot, type Value } from '../slots';
import { ObjectFields } from './ObjectControl';
import { useFocusNew } from './useFocusNew';

/** A list of a few choices: a chip to tick for each. With `all` (`"default": "all"`), unset is
 *  every choice: all shown ticked, and all ticked is unset again. */
function ChoiceChips({ choices, name, id, list, put, all, label = String }: { choices: (string | number)[]; name: string; id?: string; list: () => Json[]; put: (a: Json[]) => void; all?: boolean; label?: (c: string | number) => string }) {
  const ticked = () => (all && !list().length ? choices : list());
  const tick = (c: string | number, on: boolean) => {
    const now = on ? [...ticked(), c] : ticked().filter(x => x !== c);
    put(all && choices.every(x => now.includes(x)) ? [] : now);
  };
  return (
    <div className="chips" id={id} role="group">
      {choices.map(c => (
        <label key={c}>
          <input type="checkbox" name={`${name}.${c}`} checked={ticked().includes(c)}
            onChange={e => tick(c, e.target.checked)} />
          {label(c)}
        </label>
      ))}
    </div>
  );
}

/** What an agent suggests for a list's entries (`suggest`, from `suggestFrom`): the names, or why
 *  there are none; undefined while they come, or for a list without. */
function useSuggestions(items: SettingSpec): string[] | string | undefined {
  const [got, setGot] = useState<string[] | string>();
  const { suggest, suggestFrom } = items;
  useEffect(() => {
    if (!suggest || !suggestFrom) return;
    let live = true;
    getSuggestions(suggestFrom).then(
      all => live && setGot(all[suggest] ?? []),
      e => live && setGot(message(e)));
    return () => { live = false; };
  }, [suggest, suggestFrom]);
  return got;
}

/** What a form draws under the fields of an object of its list (an authentication's part at Google), by what the object holds. */
export const UnderItem = createContext<((o: JsonObject) => ReactNode) | null>(null);

/** An object in a list: its name (and the choice it was given first: an auth's type) on a row to
 *  click, its fields folded under it. A new one, nameless yet, starts unfolded. */
function Item({ items, v, i, slot, name, drop, up, grouped }: { items: SettingSpec; v: Json; i: number; slot: Slot; name: string; drop: () => void; up?: () => void; grouped: boolean }) {
  const o = isObject(v) ? v : {};
  const named = items.title ? o[items.title] : undefined;
  const title = named ? String(named) : `#${i + 1}`;
  const kind = !grouped && items.fields?.find(f => f.type === 'enum' && f.key && typeof o[f.key] === 'string');
  const [open, setOpen] = useState(!named);
  const body = useId();
  const under = useContext(UnderItem);
  return (
    <div className={'item' + (open ? ' open' : '')}>
      <div className="head">
        <button type="button" className="toggle" aria-expanded={open} aria-controls={body} onClick={() => setOpen(!open)}>
          <span className="chev" aria-hidden="true" />
          <b>{title}</b>
          {kind && <span className="count">{String(o[kind.key!])}</span>}
        </button>
        {up && <button type="button" className="move" title="Move up" aria-label={`Move ${title} up`} onClick={up}>↑</button>}
        <button type="button" className="remove" title="Remove" aria-label={`Remove ${title}`} onClick={drop}>✕</button>
      </div>
      <div className="fold" id={body} inert={!open}>
        <div>
          <ObjectFields spec={items} slot={slot} name={`${name}.${i}`} set={(x: Value) => slot.set(x ?? {})} keepEmpty />
          {under?.(o)}
        </div>
      </div>
    </div>
  );
}

/** A list: a row per entry with its own remove button, objects as cards; a list of a few choices
 *  is a set of chips to tick. So is one an agent suggests entries for (`suggest`): what is available,
 *  and what is ticked though no longer there; nothing at all while there is neither. */
export function ListControl({ spec, slot, name, set, id }: ControlProps) {
  const items: SettingSpec = spec.items ?? { type: 'string' };
  const box = useRef<HTMLDivElement>(null);
  const [gen, setGen] = useState(0);  // an entry removed: the rows are drawn anew
  const group = items.groupBy;
  const focusNew = useFocusNew(box, !!group);
  const old = useRef(((slot.get() as Json[] | undefined) ?? []).length);  // grouped: the entries there before any was added
  const list = (): Json[] => (slot.get() as Json[] | undefined) ?? [];
  const put = (a: Json[]) => set(a.length ? a : undefined);
  const suggested = useSuggestions(items);
  const form = useForm();
  const all = spec.default === 'all';
  if (items.type === 'enum') return <ChoiceChips choices={items.choices ?? []} name={name} id={id} list={list} put={put} all={all} />;
  if (items.type === 'role') {
    // Every role there is but the one being edited and, in a project group's section, those that
    // orchestrate that group, and what is ticked though no longer there.
    const group = /^groupSettings\.(.+)\.plugins\./.exec(name)?.[1];
    const may = (r: string) => r !== form.role && !(group && form.roleOrchestrates?.[r]?.includes(group));
    const ticked = list().filter((v): v is string => typeof v === 'string' && !(form.roles ?? []).includes(v));
    const choices = [...new Set([...(form.roles ?? []).filter(may), ...ticked])];
    const label = (c: string | number) => ticked.includes(String(c)) ? `${c} (no such role)` : String(c);  // WEB-146
    return <ChoiceChips choices={choices} name={name} id={id} list={list} put={put} all={all} label={label} />;
  }
  if (items.suggest) {
    // What the agent cannot list (it says why, or the fetch failed) is none: only what is ticked.
    const available = Array.isArray(suggested) ? suggested : [];
    const choices = [...new Set([...available, ...list().filter(v => v !== '' && v !== null).map(String)])];
    return choices.length ? <ChoiceChips choices={choices} name={name} id={id} list={list} put={put} /> : null;
  }

  const at = (i: number): Slot => ({
    get: () => list()[i],
    set: v => { const a = [...list()]; a[i] = v as Json; put(a); },
  });
  const drop = (i: number) => () => {
    const a = [...list()];
    a.splice(i, 1);
    if (i < old.current) old.current--;
    setGen(g => g + 1);
    put(a);
  };
  // An entry's order matters where it is not grouped (an agent's profiles, listed in order).
  const up = (i: number) => () => {
    const a = [...list()];
    [a[i - 1], a[i]] = [a[i]!, a[i - 1]!];
    setGen(g => g + 1);
    put(a);
  };
  // A new entry starts empty (left out when saved while still empty), its first input focused.
  const add = () => {
    focusNew();
    set([...list(), items.type === 'object' ? {} : '']);
  };
  const item = (v: Json, i: number) =>
    <Item key={gen + '.' + i} items={items} v={v} i={i} slot={at(i)} name={name} drop={drop(i)} up={!group && i > 0 ? up(i) : undefined} grouped={!!group} />;
  if (group) {
    // New entries stay on top, newest first, while they are edited: no jumping into a group as their type is picked.
    const all = list().map((v, i) => [v, i] as const);
    const by = (v: Json) => String((isObject(v) && v[group]) || '');
    const groups = [...new Set(all.slice(0, old.current).map(([v]) => by(v)))].sort();
    const addButton = <button type="button" className="add" onClick={add}>Add</button>;
    return (
      <div className="entries" ref={box}>
        {addButton}
        {all.slice(old.current).reverse().map(([v, i]) => item(v, i))}
        {groups.map(g => (
          <div className="kind" key={g}>
            <h5>{g || 'No ' + group}</h5>
            {all.slice(0, old.current).filter(([v]) => by(v) === g).map(([v, i]) => item(v, i))}
          </div>
        ))}
      </div>
    );
  }
  return (
    <div className="entries" ref={box}>
      {list().map((v, i) => {
        const key = gen + '.' + i, first = i === 0 ? id : undefined;
        if (items.type === 'object') return item(v, i);
        return (
          <div className="entry" key={key}>
            <input name={`${name}.${i}`} defaultValue={String(v ?? '')} placeholder={items.placeholder || ''} autoComplete="off" spellCheck={false}
              className={items.monospace ? 'mono' : undefined} id={first}
              onChange={e => at(i).set(items.type === 'integer' ? Number(e.target.value) : e.target.value)} />
            <button type="button" className="remove" title="Remove" aria-label={'Remove ' + (v ? String(v) : 'entry')} onClick={drop(i)}>✕</button>
          </div>
        );
      })}
      <button type="button" className="add" onClick={add}>Add</button>
    </div>
  );
}
