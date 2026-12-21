import { useId } from 'react';
import { placeholder, type ControlProps } from '../Control';
import { useBad } from '../FormContext';

/** One line of text (a path in the monospace face); emptied, it is unset. With `choices`, it offers
 *  them (a <datalist>) and still takes any other text typed in. */
export function StringControl({ spec, slot, name, set, id, mono }: ControlProps & { mono?: boolean }) {
  const [bad, setBad] = useBad();
  const listId = useId();
  const offered = spec.choices?.length ? spec.choices : undefined;
  const v = slot.get();
  const classes = [spec.monospace || mono ? 'mono' : '', bad ? 'bad' : ''].filter(Boolean).join(' ');
  return (<>
    <input id={id} name={name} type="text" placeholder={placeholder(spec)} defaultValue={String(v ?? '')}
      autoComplete="off" spellCheck={false} className={classes || undefined} list={offered && listId}
      onChange={e => {
        setBad(!!spec.pattern && !new RegExp(`^(?:${spec.pattern})$`).test(e.target.value));
        set(e.target.value === '' ? undefined : e.target.value);
      }} />
    {offered && <datalist id={listId}>{offered.map(c => <option key={c} value={c} />)}</datalist>}
  </>);
}
