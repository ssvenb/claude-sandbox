import { createContext, useContext, useEffect, useMemo, useState } from 'react';

/** What every control of the settings form shares. */
export interface FormHandle {
  /** A value of the draft changed: the form is drawn again. */
  changed: () => void;
  /** A control holds, or no longer holds, what is not a value yet (JSON that does not parse): such block Save. */
  mark: (token: object, bad: boolean) => void;
  /** The roles there are (roles.json), for a list of them, and the one the form is of, if any. */
  roles?: string[];
  role?: string;
  /** Each role's label, where it has one: what a dropdown of roles shows. */
  roleLabels?: Record<string, string>;
  /** The project groups each role orchestrates (ORC-219), as the server answers, where it orchestrates any:
   *  no role an orchestrator of that group may start (ORC-73, ORC-83). */
  roleOrchestrates?: Record<string, string[]>;
}

export const FormContext = createContext<FormHandle | null>(null);

export function useForm(): FormHandle {
  const form = useContext(FormContext);
  if (!form) throw new Error('not inside the settings form');
  return form;
}

/** Whether a control holds something that is not a value yet, and how to say so. */
export function useBad(): [boolean, (bad: boolean) => void] {
  const form = useForm();
  const token = useMemo(() => ({}), []);
  const [bad, setBad] = useState(false);
  useEffect(() => () => form.mark(token, false), [form, token]);
  return [bad, b => { form.mark(token, b); setBad(b); }];
}
