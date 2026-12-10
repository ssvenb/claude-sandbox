import type { Model } from '../../api/events';

interface ModelProps {
  models: Model[];
  /** The model the session runs on, which the agent may not list. */
  model?: string;
  disabled?: boolean;
  onChoose: (id: string) => void;
}

const named = (m: Model): string => (m.name === m.id || !m.description ? m.name : `${m.name} (${m.description.split(' · ')[0]})`);

/** The agent's models, once it said which it has (WEB-213); none listed, none shown (WEB-215). */
export function ModelPicker({ models, model, disabled, onChoose }: ModelProps) {
  const known = models.some(m => m.id === model);
  return (
    <select id="model" aria-label="Model" disabled={disabled} hidden={!models.length} value={models.length ? model || models[0]!.id : ''} onChange={e => onChoose(e.target.value)}>
      {!known && model && <option value={model}>{model}</option>}
      {models.map(m => <option key={m.id} value={m.id} title={m.description || ''}>{named(m)}</option>)}
    </select>
  );
}

interface EffortProps {
  efforts: string[];
  effort?: string;
  disabled?: boolean;
  onChoose: (level: string) => void;
}

/** How hard the agent thinks, where it lets you choose for the model it runs on (WEB-214, WEB-215). */
export function EffortPicker({ efforts, effort, disabled, onChoose }: EffortProps) {
  const known = !effort || efforts.includes(effort);
  return (
    <select id="effort" aria-label="Reasoning effort" disabled={disabled} hidden={!efforts.length} value={efforts.length ? effort || efforts[0] : ''} onChange={e => onChoose(e.target.value)}>
      {!known && efforts.length > 0 && <option value={effort}>{effort}</option>}
      {efforts.map(level => <option key={level} value={level}>{level}</option>)}
    </select>
  );
}

/** The efforts the agent offers for `model`: the model's own where it lists them (Copilot's), else
 *  the agent's. */
export function effortsFor(models: Model[], efforts: string[] | undefined, model?: string): string[] {
  return models.find(m => m.id === model)?.efforts ?? efforts ?? [];
}
