import type { BranchState, Entry, Inventory, SidebarState } from '../types';
import { tr, requestCount } from './i18n';
export type { Entry, Inventory, Phase, SidebarState } from '../types';

export const SCHEMA = 2;
export const PREVIEW_CHARS = 80;

export function initialState(): SidebarState {
  return { modelVersion: 3, sessionId: null, scope: null, generation: 0,
    refreshGeneration: 0, navigationGeneration: 0, opened: false, verified: false,
    phase: 'idle', branch: null, terminalCount: 0, entries: [], selected: null,
    navigationTarget: null, pending: false, status: '', directoryStatus: tr('尚未读取会话目录', 'Session not read yet'),
    windowStart: 0, windowAnchor: null, windowCapacity: 0 };
}

export function migrateState(value: unknown): SidebarState {
  if (!value || typeof value !== 'object') return initialState();
  const old = value as Partial<SidebarState>;
  if (old.modelVersion === 3) {
    if (!('members' in old)) return value as SidebarState;
    // 旧版本保存整条父链。校验只在读取清单时使用它，不随界面状态反复传输。
    const { members: _chain, ...rest } = old;
    return rest as SidebarState;
  }
  const entries = Array.isArray(old.entries) ? old.entries.filter(entry => entry
    && typeof entry.uuid === 'string' && entry.uuid && typeof entry.preview === 'string') : [];
  const integer = (number: unknown) => Number.isSafeInteger(number) && (number as number) >= 0 ? number as number : 0;
  const start = entries.length ? Math.min(integer(old.windowStart), entries.length - 1) : 0;
  return { ...initialState(), sessionId: typeof old.sessionId === 'string' ? old.sessionId : null,
    entries, selected: entries.some(entry => entry.uuid === old.selected) ? old.selected! : null,
    windowStart: start, windowAnchor: entries[start]?.uuid ?? null,
    generation: integer(old.generation) + 1, refreshGeneration: integer(old.refreshGeneration) + 1,
    navigationGeneration: integer(old.navigationGeneration) + 1,
    directoryStatus: tr('上次目录待核对；定位不可用', 'Previous list unverified; jump unavailable') };
}

function clean(text: string): string {
  return text.replace(/\s+/g, ' ').replace(/[\u0000-\u001f\u007f-\u009f]/g, '').trim();
}

function clusters(text: string): string[] {
  const result: string[] = [];
  let join = false;
  let regional = 0;
  for (const ch of Array.from(text)) {
    const code = ch.codePointAt(0)!;
    const isRegional = code >= 0x1f1e6 && code <= 0x1f1ff;
    const attached = /\p{Mark}/u.test(ch) || code === 0xfe0e || code === 0xfe0f
      || (code >= 0x1f3fb && code <= 0x1f3ff) || (code >= 0xe0020 && code <= 0xe007f);
    if (result.length && (attached || join || code === 0x200d || (isRegional && regional % 2 === 1)))
      result[result.length - 1] += ch;
    else result.push(ch);
    join = code === 0x200d;
    regional = isRegional ? regional + 1 : 0;
  }
  return result;
}

function clusterColumns(cluster: string): number {
  if (/\p{Extended_Pictographic}|\p{Regional_Indicator}/u.test(cluster) || cluster.includes('️')) return 2;
  let width = 0;
  for (const ch of Array.from(cluster)) {
    const code = ch.codePointAt(0)!;
    if (/\p{Mark}/u.test(ch) || code === 0x200d || code === 0xfe0e || code === 0xfe0f) continue;
    const wide = code >= 0x1100 && (code <= 0x115f || code === 0x2329 || code === 0x232a
      || (code >= 0x2e80 && code <= 0xa4cf && code !== 0x303f)
      || (code >= 0xac00 && code <= 0xd7a3) || (code >= 0xf900 && code <= 0xfaff)
      || (code >= 0xfe10 && code <= 0xfe19) || (code >= 0xfe30 && code <= 0xfe6f)
      || (code >= 0xff00 && code <= 0xff60) || (code >= 0xffe0 && code <= 0xffe6)
      || (code >= 0x20000 && code <= 0x3fffd));
    width = Math.max(width, wide ? 2 : 1);
  }
  return width;
}

export function textColumns(text: string): number {
  return clusters(text).reduce((width, cluster) => width + clusterColumns(cluster), 0);
}

export function truncateCells(text: string, columns: number): string {
  const room = Number.isFinite(columns) ? Math.max(0, Math.floor(columns)) : 0;
  const parts = clusters(clean(text));
  if (parts.reduce((width, part) => width + clusterColumns(part), 0) <= room) return parts.join('');
  if (room < 3) return '';
  let result = '';
  let width = 0;
  for (const part of parts) {
    const next = clusterColumns(part);
    if (width + next > room - 3) break;
    result += part;
    width += next;
  }
  return `${result}...`;
}

function preview(text: string): string {
  const cleaned = clean(text);
  if (Array.from(cleaned).length <= PREVIEW_CHARS) return cleaned;
  let result = '';
  let length = 0;
  for (const part of clusters(cleaned)) {
    const next = Array.from(part).length;
    if (length + next > PREVIEW_CHARS - 3) break;
    result += part;
    length += next;
  }
  return `${result}...`;
}

export class TranscriptPending extends Error {}

export function awaitingHistory(data: Inventory): boolean {
  const { partialLastLine, invalidLines, duplicateUuid } = data.counts;
  if (invalidLines || duplicateUuid || data.branch === 'cycle') return false;
  if (!data.complete) return partialLastLine === 1;
  if (data.branch === 'confirmed') return false;
  return ['no-main-records', 'missing-parent', 'explicit-anchor-unavailable',
    'checkpoint-without-main-message'].includes(data.reason);
}

export function parseInventory(raw: string): Inventory {
  let value: unknown;
  try { value = JSON.parse(raw); } catch { throw new Error(tr('目录数据不是合法 JSON', 'Invalid JSON from session reader')); }
  if (typeof value !== 'object' || value === null) throw new Error(tr('目录数据不是对象', 'Expected a session object'));
  const data = value as Partial<Inventory> & { error?: unknown };
  if (data.schema === SCHEMA && (data.error === 'no-transcript' || data.error === 'read-failed: FileNotFoundError'))
    throw new TranscriptPending(tr('当前会话文件尚未就绪', 'Transcript not ready yet'));
  if (data.error === 'chain-output-too-large') throw new Error(tr('会话分支超出大小限制', 'Branch exceeds size limit'));
  if (typeof data.error === 'string') throw new Error(tr('无法读取会话文件', 'Cannot read transcript'));
  if (data.schema !== SCHEMA) throw new Error(tr(`目录数据版本不符：${String(data.schema)}`, `Unexpected list version: ${String(data.schema)}`));
  if (typeof data.sessionId !== 'string' || !data.sessionId) throw new Error(tr('目录数据缺少会话标识', 'Missing session ID'));
  if (!['confirmed', 'ambiguous', 'cycle', 'no-records'].includes(String(data.branch)))
    throw new Error(tr('目录数据的分支状态不可识别', 'Unknown branch state'));
  const boundary = data.boundary;
  if (!boundary || !['session-start', 'compact'].includes(boundary.kind)
      || !Number.isSafeInteger(boundary.ordinal) || boundary.ordinal < 0
      || !(boundary.id === null || typeof boundary.id === 'string')
      || typeof data.complete !== 'boolean' || typeof data.reason !== 'string')
    throw new Error(tr('目录数据缺少范围或完整性信息', 'Missing scope or integrity data'));
  if (!Array.isArray(data.members) || data.members.some(id => typeof id !== 'string' || !id))
    throw new Error(tr('有效链身份不合法', 'Invalid branch IDs'));
  const members = new Set(data.members);
  if (members.size !== data.members.length) throw new Error(tr('有效链身份不合法', 'Invalid branch IDs'));
  if (!Array.isArray(data.requests)) throw new Error(tr('目录数据缺少请求列表', 'Missing request list'));
  const seen = new Set<string>();
  const requests = data.requests.map((item, index) => {
    if (!item || typeof item.uuid !== 'string' || !item.uuid || seen.has(item.uuid)
        || typeof item.preview !== 'string') throw new Error(tr(`第 ${index + 1} 条请求不合法或重复`, `Invalid or duplicate request ${index + 1}`));
    seen.add(item.uuid);
    if (data.branch === 'confirmed' && !members.has(item.uuid))
      throw new Error(tr('请求不在已确认的有效链内', 'Request outside confirmed branch'));
    return { uuid: item.uuid, time: typeof item.time === 'string' ? item.time : null,
      preview: preview(item.preview) };
  });
  const counts = data.counts;
  if (!counts || !Number.isSafeInteger(counts.requests)
      || counts.requests !== requests.length + (counts.omittedBySize ?? 0)
      || [counts.terminalCount, counts.omittedBySize].some(n => n !== undefined && (!Number.isSafeInteger(n) || n < 0)))
    throw new Error(tr('目录计数不合法', 'Invalid request count'));
  return { schema: SCHEMA, sessionId: data.sessionId, branch: data.branch as BranchState,
    boundary, complete: data.complete, members: data.members, reason: data.reason, requests, counts };
}

export function branchNotice(branch: BranchState, terminalCount: number): string {
  if (branch === 'confirmed') return '';
  if (branch === 'ambiguous') return tr(`分支未确认（${terminalCount} 个主对话候选）`, `Unverified branch (${terminalCount} candidates)`);
  if (branch === 'cycle') return tr('分支关系不成树', 'Cycle in branch history');
  return tr('没有可读的主对话记录', 'No readable conversation');
}

export function inventoryNotice(inventory: Inventory): string {
  if (!inventory.complete) return tr('会话记录尚未读完整 · 请重试', 'Incomplete transcript · Retry');
  if (inventory.reason === 'explicit-anchor-unavailable') return tr('恢复检查点暂未找到 · 请重试', 'Resume checkpoint not found · Retry');
  if (inventory.reason === 'missing-parent') return tr('当前分支缺少连接记录 · 请重试', 'Missing parent in current branch · Retry');
  if (inventory.reason === 'checkpoint-without-main-message') return tr('恢复检查点缺少主对话记录 · 请重试', 'Checkpoint lacks a main message · Retry');
  if (inventory.branch === 'cycle') return tr('当前分支的连接存在环 · 无法定位', 'Cycle in branch history · Cannot jump');
  if (inventory.branch === 'no-records') return tr('未找到当前会话的主对话记录', 'No main conversation found');
  if (inventory.reason === 'multiple-main-terminals') return tr('当前分支有多个候选 · 请重试', 'Multiple possible branches · Retry');
  return tr('当前分支尚未确认 · 请重试', 'Branch not confirmed · Retry');
}

export function cancelNavigation(state: SidebarState): SidebarState {
  return { ...state, navigationGeneration: state.navigationGeneration + 1,
    navigationTarget: null, pending: false, status: '' };
}

export function invalidateScope(state: SidebarState): SidebarState {
  return { ...state, generation: state.generation + 1, verified: false, phase: 'loading',
    directoryStatus: tr('目录暂未确认，定位不可用', 'Unverified list; jump unavailable') };
}

export function startRefresh(state: SidebarState): SidebarState {
  return { ...invalidateScope(state), refreshGeneration: state.refreshGeneration + 1 };
}

export function setWindow(state: SidebarState, start: number, capacity: number): SidebarState {
  const maximum = Math.max(0, state.entries.length - Math.max(1, capacity));
  const windowStart = Math.min(maximum, Math.max(0, start));
  return { ...state, windowStart, windowCapacity: capacity,
    windowAnchor: state.entries[windowStart]?.uuid ?? null };
}

export function applyInventory(state: SidebarState, inventory: Inventory): SidebarState {
  const scope = `${inventory.boundary.kind}:${inventory.boundary.id ?? inventory.boundary.ordinal}`;
  if (state.sessionId !== null && state.sessionId !== inventory.sessionId) return state;
  if (!inventory.complete || inventory.branch !== 'confirmed') {
    const reason = inventoryNotice(inventory);
    return { ...state, sessionId: inventory.sessionId, verified: false, phase: 'unconfirmed',
      branch: inventory.branch, terminalCount: inventory.counts.terminalCount ?? 0, directoryStatus: reason };
  }
  const indices = new Map(inventory.requests.map((entry, index) => [entry.uuid, index]));
  const oldTop = state.windowAnchor ?? state.entries[state.windowStart]?.uuid;
  let start = oldTop ? indices.get(oldTop) : undefined;
  if (start === undefined) {
    const anchorIndex = state.entries.findIndex(entry => entry.uuid === oldTop);
    const from = anchorIndex >= 0 ? anchorIndex : state.windowStart;
    for (let index = from + 1; index < state.entries.length && start === undefined; index += 1)
      start = indices.get(state.entries[index]!.uuid);
    for (let index = Math.min(from - 1, state.entries.length - 1); index >= 0 && start === undefined; index -= 1)
      start = indices.get(state.entries[index]!.uuid);
  }
  const selected = state.selected && indices.has(state.selected) ? state.selected : null;
  const changedScope = state.scope !== null && state.scope !== scope;
  const next = { ...state, sessionId: inventory.sessionId, scope, verified: true, phase: 'ready' as const,
    generation: changedScope ? state.generation + 1 : state.generation,
    branch: inventory.branch, terminalCount: inventory.counts.terminalCount ?? 0,
    entries: inventory.requests, selected,
    status: state.selected && !selected ? tr('选中请求已移出目录', 'Selected request no longer listed') : state.status,
    directoryStatus: inventory.requests.length ? `${requestCount(inventory.requests.length)}${inventory.counts.omittedBySize ? tr(' · 部分早期条目未显示', ' · Some older requests omitted') : ''}`
      : inventory.counts.omittedBySize ? tr('请求条目因输出大小未显示；不是空目录', 'Requests omitted due to size limit') : tr('当前有效范围没有用户请求', 'No requests in this scope') };
  return setWindow(next, start ?? 0, state.windowCapacity);
}

export function failInventory(state: SidebarState, reason: string): SidebarState {
  return { ...state, phase: 'failed', verified: false, directoryStatus: reason };
}

export function moveSelection(state: SidebarState, delta: number): SidebarState {
  if (!state.entries.length) return state;
  const current = state.entries.findIndex(row => row.uuid === state.selected);
  const next = current < 0 ? Math.min(state.entries.length - 1, state.windowStart)
    : Math.min(state.entries.length - 1, Math.max(0, current + delta));
  return { ...state, selected: state.entries[next]?.uuid ?? null, status: '' };
}

export type LocateCheck = { ok: true; target: string; next: SidebarState } | { ok: false; reason: string };
export function beginLocate(state: SidebarState, requested: string | null = state.selected): LocateCheck {
  if (!state.opened) return { ok: false, reason: tr('目录已关闭', 'List closed') };
  if (!state.verified || state.phase !== 'ready') return { ok: false, reason: tr('目录暂未确认，定位不可用', 'Unverified list; jump unavailable') };
  if (!requested) return { ok: false, reason: tr('没有选中项', 'No selection') };
  if (!state.entries.some(row => row.uuid === requested)) return { ok: false, reason: tr('请求已不在当前目录', 'Request no longer listed') };
  return { ok: true, target: requested, next: { ...state, selected: requested,
    navigationGeneration: state.navigationGeneration + 1, navigationTarget: requested, pending: true, status: '' } };
}

export type NavigationTicket = { sessionId: string | null; generation: number; navigationGeneration: number; target: string };
export function ticketFor(state: SidebarState): NavigationTicket {
  return { sessionId: state.sessionId, generation: state.generation,
    navigationGeneration: state.navigationGeneration, target: state.navigationTarget! };
}

export function currentNavigation(state: SidebarState, ticket: NavigationTicket): boolean {
  return state.opened && state.sessionId === ticket.sessionId
    && state.navigationGeneration === ticket.navigationGeneration && state.navigationTarget === ticket.target;
}

export type LocateOutcome = { ok: true } | { ok: false; reason: string };
export function finishLocate(state: SidebarState, ticket: NavigationTicket, outcome: LocateOutcome): SidebarState {
  if (!currentNavigation(state, ticket)) return state;
  if (state.generation !== ticket.generation || !state.verified)
    return { ...state, pending: false, navigationTarget: null, status: tr('定位期间范围已变化；未采用旧结果', 'Scope changed during jump; result ignored') };
  return { ...state, pending: false, navigationTarget: null,
    status: outcome.ok ? '' : tr(`定位失败：${outcome.reason}`, `Jump failed: ${outcome.reason}`) };
}

export function formatRow(entry: Entry, selected: boolean, width: number): string {
  if (width < 5) return '';
  return `${selected ? '> ' : '  '}${truncateCells(entry.preview, width - 2)}`;
}
