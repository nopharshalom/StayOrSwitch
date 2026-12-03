export type Advice = 'STAY' | 'SWITCH' | 'MONITOR' | 'UNDETERMINED' | 'NOT_APPLICABLE';
export type Instruction = { line: string; station: string; direction: string | null; exit: string };
export type Decision = {
  action: Advice;
  seconds: number | null;
  stay: number | null;
  alternative: number | null;
  complete: boolean;
  instructions: Instruction[];
  reason: string;
};

export function minutes(seconds: number | null) {
  return seconds === null ? 'Unavailable' : `${Math.round(seconds / 60)} min`;
}
