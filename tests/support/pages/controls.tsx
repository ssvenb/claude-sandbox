// The settings form's controls, drawn on their own: a value of a draft to read and write, in a form
// that notes what changed and which controls hold what is not a value yet.
import { render } from '@testing-library/react';
import type { JsonObject, SettingSpec } from '@ui/api/types';
import { Field } from '@ui/components/settings/Field';
import { FormContext } from '@ui/components/settings/FormContext';
import { slot } from '@ui/components/settings/slots';
import { useMemo, useReducer, type ReactNode } from 'react';

export function inForm(children: () => ReactNode) {
  const bad = new Set<object>();
  function Form() {
    const [, changed] = useReducer((n: number) => n + 1, 0);
    const form = useMemo(() => ({ changed, mark: (token: object, isBad: boolean) => void (isBad ? bad.add(token) : bad.delete(token)) }), []);
    return <FormContext value={form}>{children()}</FormContext>;
  }
  return { ...render(<Form />), bad };
}

/** The field of `spec` over `draft.value`, as the form draws it. */
export function control(spec: SettingSpec, value?: JsonObject[string]) {
  const draft: JsonObject = value === undefined ? {} : { value };
  const at = slot(() => draft, 'value');
  const drawn = inForm(() => <Field spec={{ key: 'value', ...spec }} slot={at} name="value" />);
  return { ...drawn, draft };
}
