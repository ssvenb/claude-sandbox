// A settings sheet is a section per owner (one the sandbox defines, an agent's or a plugin's own),
// its settings rows in it, one section shown at a time, picked in the sheet's nav. The filter keeps the cards, or the settings of a card, that mention what it is given.
import { createContext, type ReactNode } from 'react';
import type { SettingSpec } from '../../api/types';
import type { FieldProps } from './Field';

/** A row of a section: a setting, or an action (`node`, drawn as it is: a button with its label). In a
 *  section the sandbox defines, an agent's or a plugin's rows are headed by its name. */
export type CardField = FieldProps & { group?: string; node?: ReactNode };

/** A section of a settings sheet: its title, its rows. */
export interface CardSpec {
  key: string;
  title: string;
  description?: string;
  fields: CardField[];
  /** Beside its title: a plugin's switch. */
  right?: ReactNode;
  /** Under its rows. */
  after?: ReactNode;
  /** Switched off: dimmed, its settings not shown. */
  off?: boolean;
  /** More for the filter to find the section by. */
  more?: string;
  /** Whether the file holds something of it (its lamp in the sheet's nav is lit); by default,
   *  whether one of its rows has a value. */
  lit?: boolean;
}

/** Whether the file holds something of a section. */
export const isLit = (card: CardSpec): boolean => card.lit ?? card.fields.some(f => !f.node && f.slot.get() !== undefined);

/** What a sheet's sections share: which one is shown (all the filter found, while it is set). */
export const SectionsContext = createContext<{ selected: string } | null>(null);

const searchOf = (spec: SettingSpec, group = ''): string => [spec.label, spec.key, spec.description, group].join(' ').toLowerCase();

/** What of a card the filter `q` (in lower case) keeps: nothing of it, or which of its fields;
 *  `hit`, the card itself matches, so all of it is kept. */
export function filtered(card: CardSpec, q: string): { hidden: boolean; hit: boolean; hiddenFields: boolean[] } {
  const hit = !q || ([card.title, card.description].join(' ').toLowerCase() + (card.more ?? '')).includes(q);
  const hits = card.fields.map(f => searchOf(f.spec, f.group).includes(q));
  return { hidden: !hit && !hits.some(Boolean), hit, hiddenFields: hits.map(found => !!q && !hit && !found) };
}
