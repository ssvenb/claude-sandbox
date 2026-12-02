import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Card } from '@ui/components/settings/Card';
import { isLit, SectionsContext, type CardSpec } from '@ui/components/settings/cards';
import { inForm } from './controls';

const field = (label: string) => ({ spec: { key: label.toLowerCase(), label }, slot: { get: () => undefined, set: () => {} }, name: label.toLowerCase() });
const card = (over: Partial<CardSpec> = {}): CardSpec => ({ key: 'gh', title: 'GitHub', description: 'Pull requests', fields: [field('Token'), field('Owner')], ...over });
const section = (key = 'gh') => document.querySelector(`[data-card=${key}]`)!;

describe('Card', () => {
  it('is a section: its title, its description behind an ⓘ, a row per setting', () => {
    inForm(() => <Card card={card()} query="" />);
    expect(screen.getByRole('heading', { name: 'GitHub' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'About GitHub' })).toBeTruthy();
    expect(section().className).toBe('card');
    expect([...section().querySelectorAll('.field label')].map(l => l.textContent)).toEqual(['Token', 'Owner']);
  });

  it('shows only when it is the one picked in the nav around it, staying in the form otherwise', () => {
    inForm(() => <SectionsContext value={{ selected: 'other' }}><Card card={card()} query="" /></SectionsContext>);
    expect(section().className).toBe('card hidden');
    inForm(() => <SectionsContext value={{ selected: 'gl' }}><Card card={card({ key: 'gl' })} query="" /></SectionsContext>);
    expect(section('gl').className).toBe('card');
  });

  it('shows while the filter is set, whatever is picked, with only the rows it found', () => {
    inForm(() => <SectionsContext value={{ selected: 'other' }}><Card card={card()} query="owner" /></SectionsContext>);
    expect(section().className).toBe('card');
    expect([...section().querySelectorAll('.field')].map(f => f.className)).toEqual(['field hidden', 'field']);
  });

  it('is hidden when the filter finds nothing in it', () => {
    inForm(() => <Card card={card()} query="kvm" />);
    expect(section().className).toBe('card hidden');
  });

  it("dims a section switched off, its rows not shown", () => {
    inForm(() => <Card card={card({ off: true })} query="" />);
    expect(section().className).toBe('card off');
    expect(section().querySelector('.fields')!.className).toBe('fields hidden');
  });

  it('draws an action as a row of its own, found by its label', () => {
    const action = { ...field('Update'), node: <button type="button">Update now</button> };
    inForm(() => <Card card={card({ fields: [field('Token'), action] })} query="update" />);
    expect([...section().querySelectorAll('.field')].map(f => f.className)).toEqual(['field hidden', 'field action']);
    expect(screen.getByRole('button', { name: 'Update now' })).toBeTruthy();
  });

  it("says whether the file holds something of it: a value in one of its rows, or what it is told", () => {
    const set = { ...field('Token'), slot: { get: () => 'x', set: () => {} } };
    expect(isLit(card())).toBe(false);
    expect(isLit(card({ fields: [set] }))).toBe(true);
    expect(isLit(card({ lit: true }))).toBe(true);
  });
});
