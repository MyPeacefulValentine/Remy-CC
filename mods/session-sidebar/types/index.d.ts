export type Entry = { uuid: string; time: string | null; preview: string };
export type BranchState = 'confirmed' | 'ambiguous' | 'cycle' | 'no-records';
export type Phase = 'idle' | 'loading' | 'ready' | 'unconfirmed' | 'failed';
export type Inventory = {
  schema: number;
  sessionId: string;
  branch: BranchState;
  boundary: { kind: 'session-start' | 'compact'; ordinal: number; id: string | null };
  complete: boolean;
  members: string[];
  reason: string;
  requests: Entry[];
  counts: { requests: number; terminalCount?: number; omittedBySize?: number;
    partialLastLine?: number; invalidLines?: number; duplicateUuid?: number };
};
export type SidebarState = {
  modelVersion: 3;
  sessionId: string | null;
  scope: string | null;
  generation: number;
  refreshGeneration: number;
  navigationGeneration: number;
  opened: boolean;
  verified: boolean;
  phase: Phase;
  branch: BranchState | null;
  terminalCount: number;
  entries: Entry[];
  selected: string | null;
  navigationTarget: string | null;
  pending: boolean;
  status: string;
  directoryStatus: string;
  windowStart: number;
  windowAnchor: string | null;
  windowCapacity: number;
};
export type SidebarStored = { state: SidebarState };

declare module 'claude-code' {
  interface PluginState {
    'session-sidebar': { sidebar: Shaped<SidebarStored> };
  }
}
