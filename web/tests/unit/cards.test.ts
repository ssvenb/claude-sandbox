import { describe, expect, it } from 'vitest';
import { filtered, type CardSpec } from '@ui/components/settings/cards';
import type { FieldProps } from '@ui/components/settings/Field';

const field = (label: string, key = label.toLowerCase(), description = ''): FieldProps =>
  ({ spec: { label, key, description }, slot: { get: () => undefined, set: () => {} }, name: key });
const card = (over: Partial<CardSpec> = {}): CardSpec =>
  ({ key: 'k', title: 'GitHub', description: 'Pull requests', fields: [field('Token'), field('Owner', 'owner', 'whose repos')], ...over });

describe('cards', () => {
  it('keeps everything without a filter', () => {
    expect(filtered(card(), '')).toEqual({ hidden: false, hit: true, hiddenFields: [false, false] });
  });

  it("keeps all of a card whose title or description matches, or what it is also found by", () => {
    expect(filtered(card(), 'github')).toEqual({ hidden: false, hit: true, hiddenFields: [false, false] });
    expect(filtered(card(), 'pull')).toMatchObject({ hit: true });
    expect(filtered(card({ more: ' briefing' }), 'brief')).toMatchObject({ hit: true });
  });

  it("keeps only the fields that match by label, key or description", () => {
    expect(filtered(card(), 'repos')).toEqual({ hidden: false, hit: false, hiddenFields: [true, false] });
  });

  it('keeps a card for a card under it that matches, and hides one where nothing does', () => {
    const outer = card({ title: 'Agents', description: '', fields: [], cards: [card({ title: 'claude' })] });
    expect(filtered(outer, 'claude').hidden).toBe(false);
    expect(filtered(outer, 'nothing like it').hidden).toBe(true);
  });
});
