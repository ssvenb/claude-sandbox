import { Fragment, useContext } from 'react';
import { filtered, SectionsContext, type CardSpec } from './cards';
import { Field, Info } from './Field';

/** A section of a settings sheet (one the sandbox defines, an agent's or a plugin's own): its
 *  title, its description behind an ⓘ, and its settings, a row each, always all of them: those
 *  of a plugin switched off are greyed out and take no input. In a sheet with a nav only
 *  the section picked there shows; while the filter is set, every section it found something in.
 *  The others stay in the form, so what was typed in them is kept. */
export function Card({ card, query }: { card: CardSpec; query: string }) {
  const { hidden, hiddenFields } = filtered(card, query);
  const sections = useContext(SectionsContext);
  const shown = query ? !hidden : !sections || sections.selected === card.key;
  return (
    <section data-card={card.key} className={['card', card.off && 'off', !shown && 'hidden'].filter(Boolean).join(' ')}>
      <div className="head">
        <h3>{card.title}</h3>
        {card.description && <Info text={card.description} about={card.title} />}
        {card.right}
      </div>
      <div className="fields">
        {card.fields.map(({ group, node, ...field }, k) => {
          // An agent's or a plugin's settings in a section the sandbox defines: under its name,
          // which goes with them when the filter keeps none of them.
          const head = group && group !== card.fields[k - 1]?.group;
          const none = card.fields.every((f, j) => f.group !== group || hiddenFields[j]);
          return (
            <Fragment key={field.name}>
              {head && <h4 className={'group' + (none ? ' hidden' : '')}>{group}</h4>}
              {node ? <div className={'field action' + (hiddenFields[k] ? ' hidden' : '')} inert={card.off}>{node}</div> : <Field {...field} hidden={hiddenFields[k]} disabled={card.off || field.disabled} />}
            </Fragment>
          );
        })}
      </div>
      {card.after}
    </section>
  );
}
