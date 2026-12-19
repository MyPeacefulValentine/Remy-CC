import { expect, test } from 'claude-code/testing';
import type { Inventory } from '../types';
import { applyInventory, beginLocate, cancelNavigation, failInventory, finishLocate, initialState,
  migrateState, setWindow, startRefresh, ticketFor } from './catalog';

const fixture = (ids = ['a', 'b', 'c', 'd', 'e'], branch: 'confirmed' | 'ambiguous' = 'confirmed'): Inventory => ({
  schema: 2, sessionId: 'repair', branch,
  boundary: { kind: 'session-start', ordinal: 0, id: null },
  complete: true, members: ids, reason: 'synthetic',
  requests: branch === 'confirmed' ? ids.map(uuid => ({ uuid, time: null, preview: uuid })) : [],
  counts: { requests: branch === 'confirmed' ? ids.length : 0, terminalCount: branch === 'confirmed' ? 1 : 232 },
});
const ready = () => setWindow({ ...applyInventory(initialState(), fixture()), opened: true }, 1, 2);

test('歧义和失败保留浏览状态但禁止定位，恢复不自动导航', () => {
  const previous = { ...ready(), selected: 'c' };
  for (const next of [applyInventory(previous, fixture([], 'ambiguous')), failInventory(previous, 'failed')]) {
    expect(next.entries).toEqual(previous.entries);
    expect(next.selected).toBe('c');
    expect(next.windowAnchor).toBe('b');
    expect(beginLocate(next).ok).toBe(false);
    const restored = applyInventory(next, fixture());
    expect(restored.selected).toBe('c');
    expect(restored.pending).toBe(false);
    expect(restored.windowAnchor).toBe('b');
  }
});

test('顶部前删除条目和末尾追加保持同一顶部身份', () => {
  const previous = ready();
  expect(applyInventory(previous, fixture(['b', 'c', 'd', 'e'])).windowStart).toBe(0);
  const appended = applyInventory(previous, fixture(['a', 'b', 'c', 'd', 'e', 'f']));
  expect(appended.windowStart).toBe(1);
  expect(appended.windowAnchor).toBe('b');
});

test('删除顶部优先选窗口后继身份，不是选择或定位替代项', () => {
  const previous = { ...ready(), selected: 'b' };
  const next = applyInventory(previous, fixture(['a', 'c', 'd', 'e']));
  expect(next.windowAnchor).toBe('c');
  expect(next.selected).toBe(null);
  expect(next.status).toBe('选中请求已移出目录');
  expect(next.pending).toBe(false);
});

test('窗口后继全部消失时使用前驱，尾部预算允许clamp', () => {
  const previous = setWindow(ready(), 3, 1);
  const next = applyInventory(previous, fixture(['a', 'b', 'c']));
  expect(next.windowAnchor).toBe('c');
  const clamped = applyInventory({ ...previous, windowCapacity: 2 }, fixture(['a', 'b', 'c']));
  expect(clamped.windowAnchor).toBe('b');
});

test('全部请求删除形成真空目录，不复活旧选择', () => {
  const next = applyInventory({ ...ready(), selected: 'c' }, fixture([]));
  expect(next.entries).toEqual([]);
  expect(next.selected).toBe(null);
  expect(next.windowStart).toBe(0);
  expect(next.windowAnchor).toBe(null);
  expect(next.directoryStatus).toBe('当前有效范围没有用户请求');
});

test('旧模型迁移保留合法浏览数据但丢弃返回与执行资格', () => {
  const migrated = migrateState({ modelVersion: 2, sessionId: 'repair', entries: fixture().requests,
    selected: 'c', returnAnchor: 'a', returnState: 'available', readingActive: true,
    windowStart: 1, pending: true, generation: 20, refreshGeneration: 8, navigationGeneration: 12 });
  expect(migrated.modelVersion).toBe(3);
  expect(migrated.entries.map(entry => entry.uuid)).toEqual(['a', 'b', 'c', 'd', 'e']);
  expect(migrated.selected).toBe('c');
  expect(migrated.windowAnchor).toBe('b');
  expect(migrated.opened).toBe(false);
  expect(migrated.pending).toBe(false);
  expect(migrated.verified).toBe(false);
  expect('returnAnchor' in migrated).toBe(false);
  expect('readingActive' in migrated).toBe(false);
  expect(migrated.navigationGeneration).toBe(13);
  expect(migrateState(migrated)).toEqual(migrated);
});

test('缺字段旧值和无效选择迁移不伪造执行状态', () => {
  expect(migrateState(undefined)).toEqual(initialState());
  const migrated = migrateState({ entries: fixture().requests, selected: 'gone', windowStart: 999 });
  expect(migrated.selected).toBe(null);
  expect(migrated.windowStart).toBe(4);
  expect(migrated.opened).toBe(false);
});

test('刷新和导航代次独立，旧导航结束只能清自己的在途状态', () => {
  const check = beginLocate(ready(), 'a');
  if (!check.ok) throw new Error(check.reason);
  const ticket = ticketFor(check.next);
  const refreshed = applyInventory(startRefresh(check.next), fixture());
  expect(refreshed.pending).toBe(true);
  expect(refreshed.navigationGeneration).toBe(ticket.navigationGeneration);
  const result = finishLocate(refreshed, ticket, { ok: true });
  expect(result.pending).toBe(false);
  expect(result.status).toContain('范围已变化');
});

test('不同会话的快照不覆盖当前目录', () => {
  const previous = ready();
  expect(applyInventory(previous, { ...fixture(), sessionId: 'other' })).toEqual(previous);
});

test('范围变化不继承旧导航结果或替代选择', () => {
  const check = beginLocate({ ...ready(), selected: 'c' }, 'c');
  if (!check.ok) throw new Error(check.reason);
  const next = applyInventory(check.next, { ...fixture(['x']), members: ['x'],
    boundary: { kind: 'compact', ordinal: 10, id: 'new' } });
  expect(next.selected).toBe(null);
  expect(finishLocate(next, ticketFor(check.next), { ok: true }).status).toContain('范围已变化');
});

test('最新B结果不被A覆盖，B失败也不回退执行A', () => {
  const a = beginLocate(ready(), 'a');
  if (!a.ok) throw new Error(a.reason);
  const b = beginLocate(a.next, 'b');
  if (!b.ok) throw new Error(b.reason);
  expect(finishLocate(b.next, ticketFor(a.next), { ok: true })).toEqual(b.next);
  const result = finishLocate(b.next, ticketFor(b.next), { ok: false, reason: 'B refused' });
  expect(result.status).toContain('B refused');
  expect(finishLocate(result, ticketFor(a.next), { ok: false, reason: 'A refused' })).toEqual(result);
});

test('退出取消旧发布，不清浏览，不创建隐含返回模式', () => {
  const a = beginLocate(ready(), 'a');
  if (!a.ok) throw new Error(a.reason);
  const closed = { ...cancelNavigation(a.next), opened: false };
  expect(closed.entries).toEqual(a.next.entries);
  expect(closed.windowAnchor).toBe('b');
  expect(finishLocate(closed, ticketFor(a.next), { ok: true })).toEqual(closed);
  expect(beginLocate(closed, 'a').ok).toBe(false);
});
