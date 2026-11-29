import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Card, CardGroup } from '@ui/components/settings/Card';
import type { CardSpec } from '@ui/components/settings/cards';
import { inForm } from './controls';

const field = (label: string) => ({ spec: { key: label.toLowerCase(), label }, slot: { get: () => undefined, set: () => {} }, name: label.toLowerCase() });
const card = (over: Partial<CardSpec> = {}): CardSpec => ({ key: 'gh', title: 'GitHub', description: 'Pull requests', fields: [field('Token'), field('Owner')], ...over });
const section = (key = 'gh') => document.querySelector(`[data-card=${key}]`)!;

describe('Card', () => {
  it('is folded until its head is clicked, its description behind an ⓘ while open', () => {
    inForm(() => <Card card={card()} query="" />);
    const head = screen.getByRole('button', { name: 'GitHub' });
    expect(head.getAttribute('aria-expanded')).toBe('false');
    expect(screen.queryByRole('button', { name: 'About GitHub' })).toBeNull();
    fireEvent.click(head);
    expect(head.getAttribute('aria-expanded')).toBe('true');
    expect(screen.getByRole('button', { name: 'About GitHub' })).toBeTruthy();
  });

  it('is open while the filter is set, showing only the fields it found, and hidden when it found nothing', () => {
    inForm(() => <Card card={card()} query="owner" />);
    expect(section().className).toBe('card open');
    expect([...section().querySelectorAll('.field')].map(f => f.className)).toEqual(['field hidden', 'field']);
  });

  it('is hidden when the filter finds nothing in it', () => {
    inForm(() => <Card card={card()} query="kvm" />);
    expect(section().className).toBe('card open hidden');
  });

  it("dims a card switched off, its fields not shown, and holds its cards under a heading", () => {
    inForm(() => <Card card={card({ off: true, cardsTitle: 'Plugins', cards: [card({ key: 'inner', title: 'Inner' })] })} query="" />);
    expect(section().className).toBe('card off');
    expect(section().querySelector('.fields')!.className).toBe('fields hidden');
    expect(screen.getByRole('heading', { name: 'Plugins', hidden: true })).toBeTruthy();
    expect(section('inner')).toBeTruthy();
  });
});

describe('CardGroup', () => {
  it('hides its heading when the filter keeps none of its cards', () => {
    inForm(() => <CardGroup title="Plugins" cards={[card()]} query="nothing" />);
    expect(screen.getByRole('heading', { name: 'Plugins', hidden: true }).className).toBe('hidden');
  });
});
