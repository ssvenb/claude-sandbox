import { useId, useState } from 'react';
import { filtered, type CardSpec } from './cards';
import { Field, Info } from './Field';

/** A section of the form (one the sandbox defines, an agent's or a plugin's own): its head, a row to
 *  click, and under it its settings, folded away until asked for (or while the filter is set). Its description is behind an ⓘ while it is open. Folded, they
 *  stay in the form, so what was typed in them is kept. */
export function Card({ card, query }: { card: CardSpec; query: string }) {
  const { hidden, hiddenFields } = filtered(card, query);
  const [open, setOpen] = useState(false);
  const shown = open || !!query;
  const body = useId();
  return (
    <section data-card={card.key} className={['card', card.off && 'off', shown && 'open', hidden && 'hidden'].filter(Boolean).join(' ')}>
      <div className="head">
        <button type="button" className="toggle" aria-expanded={shown} aria-controls={body} onClick={() => setOpen(!shown)}>
          <span className="chev" aria-hidden="true" />
          <b>{card.title}</b>
        </button>
        {shown && card.description && <Info text={card.description} about={card.title} />}
        {card.right}
      </div>
      <div className="fold" id={body} inert={!shown}>
        <div><div className="inner">
          <div className={'fields' + (card.off ? ' hidden' : '')}>
            {card.fields.map((field, k) => <Field key={field.name} {...field} hidden={hiddenFields[k]} />)}
          </div>
          {card.after}
        </div></div>
      </div>
    </section>
  );
}
