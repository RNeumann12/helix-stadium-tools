import type { IOType, PathIndex } from '../types/signalFlow';

export type EditorParamLike = {
  id: number | null;
  key: string;
  type: 'i' | 'f' | 'b';
  min: number;
  max: number;
  def?: number | boolean;
  property_key?: string | null;
  harness?: boolean;
};

export const BLOCK_TYPE_ORDER = [
  'amp',
  'preamp',
  'cab',
  'distortion',
  'delay',
  'reverb',
  'modulation',
  'dynamics',
  'eq',
  'pitch_synth',
  'wah_filter',
  'volume_pan',
  'looper',
  'fx_loop',
] as const;

export const rowToFlow = (row: PathIndex) => (row < 2 ? 0 : 1);

export const ioBlockIndex = (row: PathIndex, ioType: IOType) => {
  if (ioType === 'input') {
    return row % 2 === 0 ? 0 : 14;
  }
  return row % 2 === 0 ? 13 : 27;
};

export const effectBlockIndex = (row: PathIndex, slot: number) => (row % 2 === 0 ? slot + 1 : slot + 15);

export const paramStateKey = (param: EditorParamLike) => {
  const key = param.id !== null ? String(param.id) : param.property_key ?? param.key;
  return param.harness && param.id !== null ? `h:${param.id}` : key;
};

export const buildParamDefaults = (params: EditorParamLike[]) =>
  params.reduce<Record<string, number | boolean>>((acc, param) => {
    const key = paramStateKey(param);
    if (!key || param.def === undefined) return acc;
    acc[key] = param.def;
    return acc;
  }, {});

export const clampParamValue = (param: EditorParamLike, value: number | boolean) => {
  if (param.type === 'b') {
    return typeof value === 'boolean' ? value : Boolean(Number(value));
  }
  const numeric = typeof value === 'boolean' ? (value ? 1 : 0) : Number(value);
  if (!Number.isFinite(numeric)) {
    return null;
  }
  let next = param.type === 'i' ? Math.round(numeric) : numeric;
  if (typeof param.min === 'number') {
    next = Math.max(param.min, next);
  }
  if (typeof param.max === 'number') {
    next = Math.min(param.max, next);
  }
  return next;
};

export const isUsefulRealName = (realName?: string | null) =>
  Boolean(realName && realName.trim() && realName.trim().toLowerCase() !== 'line 6 original');

export const blockLabelOverrideKey = (
  activePresetStorageId: number | null | undefined,
  path: number,
  blockId: number | undefined,
  modelId: number
) => `${activePresetStorageId ?? 'live'}:${path}:${blockId ?? 'slot'}:${modelId}`;
