import { describe, expect, it } from 'vitest';
import type { JsonObject } from '@ui/api/types';
import { clone, isObject, ON, pretty, shownIn, slot, tidy } from '@ui/components/settings/slots';

describe('slots', () => {
  it('reads and writes one value of an object, made when it is first written', () => {
    let held: JsonObject | undefined;
    const s = slot(create => (create ? (held ??= {}) : held), 'agent');
    expect(s.get()).toBeUndefined();
    s.set('an-agent');
    expect(held).toEqual({ agent: 'an-agent' });
    s.set(undefined);
    expect(held).toEqual({});
  });

  it('takes the usual spellings of on as on', () => {
    expect(ON).toEqual([true, 1, '1', 'true']);
  });

  it('copies a value deeply, and writes it as JSON', () => {
    const v = { a: [1, { b: 2 }] };
    const c = clone(v);
    expect(c).toEqual(v);
    expect(c.a).not.toBe(v.a);
    expect(clone(undefined)).toBeUndefined();
    expect(pretty({ a: 1 })).toBe('{\n  "a": 1\n}');
  });

  it('knows an object from a list, null and the rest', () => {
    expect([{}, [], null, 'x', undefined].map(isObject)).toEqual([true, false, false, false, false]);
  });

  it("shows a field while the object's other values, or their defaults, are what its `when` asks", () => {
    const fields = [{ key: 'type', default: 'key' }, { key: 'path', when: { type: ['key', 'file'] } }];
    expect(shownIn(fields[1]!, { type: 'file' }, fields)).toBe(true);
    expect(shownIn(fields[1]!, { type: 'token' }, fields)).toBe(false);
    expect(shownIn(fields[1]!, {}, fields)).toBe(true);
    expect(shownIn(fields[0]!, undefined, fields)).toBe(true);
  });

  it('leaves out entries added and left empty, and a list that held only those', () => {
    expect(tidy({ a: ['', 'x', ''], b: [''], c: [], d: { e: [''] }, f: '' })).toEqual({ a: ['x'], c: [], d: {}, f: '' });
    expect(tidy(['', ['', 'y']])).toEqual([['y']]);
  });
});
