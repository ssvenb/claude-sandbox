import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { EffortPicker, ModelPicker, effortsFor } from '@ui/components/chat/Pickers';

const models = [{ id: 'opus', name: 'Opus', description: 'Most capable · for hard tasks' }, { id: 'haiku', name: 'haiku' }];
const options = (name: string) => [...(screen.getByRole('combobox', { name, hidden: true }) as HTMLSelectElement).options].map(o => [o.value, o.textContent]);

describe('ModelPicker', () => {
  it("names each model with the first part of its description, and picks one", () => {
    const onChoose = vi.fn();
    render(<ModelPicker models={models} model="haiku" onChoose={onChoose} />);
    expect(options('Model')).toEqual([['opus', 'Opus (Most capable)'], ['haiku', 'haiku']]);
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'opus' } });
    expect(onChoose).toHaveBeenCalledWith('opus');
  });

  it('shows the model in use even when the agent does not list it', () => {
    render(<ModelPicker models={models} model="sonnet-old" onChoose={() => {}} />);
    expect(options('Model')[0]).toEqual(['sonnet-old', 'sonnet-old']);
    expect((screen.getByRole('combobox') as HTMLSelectElement).value).toBe('sonnet-old');
  });

  it('is hidden until the agent said which models it has', () => {
    render(<ModelPicker models={[]} onChoose={() => {}} />);
    expect(screen.getByRole('combobox', { hidden: true }).hidden).toBe(true);
  });
});

describe('EffortPicker', () => {
  it('offers the efforts, the first while none was said, and picks one', () => {
    const onChoose = vi.fn();
    render(<EffortPicker efforts={['low', 'high']} onChoose={onChoose} />);
    expect((screen.getByRole('combobox') as HTMLSelectElement).value).toBe('low');
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'high' } });
    expect(onChoose).toHaveBeenCalledWith('high');
  });

  it('is hidden where the agent lets you choose none', () => {
    render(<EffortPicker efforts={[]} onChoose={() => {}} />);
    expect(screen.getByRole('combobox', { hidden: true }).hidden).toBe(true);
  });

  it('shows the effort the session runs at even when the model lists it no more', () => {
    render(<EffortPicker efforts={['low', 'high']} effort="max" onChoose={() => {}} />);
    expect(options('Reasoning effort')).toEqual([['max', 'max'], ['low', 'low'], ['high', 'high']]);
    expect((screen.getByRole('combobox') as HTMLSelectElement).value).toBe('max');
  });

  it('takes no pick from an ended session', () => {
    render(<EffortPicker efforts={['low']} disabled onChoose={() => {}} />);
    expect((screen.getByRole('combobox') as HTMLSelectElement).disabled).toBe(true);
  });
});

describe('effortsFor', () => {
  it("offers the model's own efforts where it lists them, else the agent's", () => {
    const per = [{ id: 'a', name: 'A', efforts: ['low', 'high'] }, { id: 'b', name: 'B', efforts: [] }, { id: 'c', name: 'C' }];
    expect(effortsFor(per, ['x'], 'a')).toEqual(['low', 'high']);
    expect(effortsFor(per, ['x'], 'b')).toEqual([]);
    expect(effortsFor(per, ['x'], 'c')).toEqual(['x']);
    expect(effortsFor([], undefined, 'a')).toEqual([]);
  });
});
