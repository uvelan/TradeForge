type LearningTarget = {
  id: string;
  label: string;
  market: string;
  source: string;
  settings: Record<string, unknown>;
};

export function inspectSource(file: string, source: string): LearningTarget[];
export function scan(root?: string): LearningTarget[];
