import { expect, test } from 'claude-code/testing';
import { paneWindow, revealSelection, scrollWindow } from './layout';

test('正常窗口标题两行，反馈和操作各一行', () => {
  expect(paneWindow(100, -1, 0, 13)).toEqual({ rows: 13, headerRows: 2, listRows: 9, previewRows: 0,
    controlsRows: 1, statusRows: 1, footerRows: 2, footerTop: 11,
    capacity: 9, start: 0, end: 9 });
});

test('有长预览的目录也保留反馈与操作位置', () => {
  const window = paneWindow(100, -1, 0, 13, true);
  expect(window.capacity).toBe(6);
  expect(window.footerRows).toBe(2);
  expect(window.footerTop).toBe(11);
});

test('头部中段和末尾的固定区位置相同', () => {
  for (const start of [0, 33, 91]) {
    const window = paneWindow(100, -1, start, 13);
    expect(window.start).toBe(start);
    expect(window.footerTop).toBe(11);
    expect(window.capacity).toBe(9);
  }
});

test('窗口不会自动跟随选中或目录末尾', () => {
  expect(paneWindow(100, 99, 0, 13).start).toBe(0);
  expect(paneWindow(101, 99, 89, 13).start).toBe(89);
  expect(paneWindow(100, -1, undefined, 13).start).toBe(0);
});

test('滚轮按单行步长移动，零和非有限增量不改变窗口', () => {
  const window = paneWindow(100, -1, 10, 13);
  for (const by of [-3, -1, 1, 3]) expect(scrollWindow(window, 100, by)).toBe(10 + by);
  expect(scrollWindow(window, 100, 0)).toBe(10);
  expect(scrollWindow(window, 100, Number.NaN)).toBe(10);
  expect(scrollWindow(window, 100, Number.POSITIVE_INFINITY)).toBe(10);
});

test('显式选择才reveal，窗口边界限制滚动', () => {
  const window = paneWindow(100, -1, 10, 13);
  expect(scrollWindow(window, 100, -1000)).toBe(0);
  expect(scrollWindow(window, 100, 1000)).toBe(91);
  expect(revealSelection(window, 100, 3)).toBe(3);
  expect(revealSelection(window, 100, 30)).toBe(22);
  expect(revealSelection(window, 100, 11)).toBe(10);
  expect(revealSelection(window, 100, -1)).toBe(10);
});

test('resize只约束合法窗口，不改变选择责任', () => {
  expect(paneWindow(100, 99, 40, 15).start).toBe(40);
  expect(paneWindow(5, 4, 40, 13).start).toBe(0);
  expect(paneWindow(100, 99, 99, 13).start).toBe(91);
  expect(paneWindow(0, -1, 40, 13).start).toBe(0);
});

test('短窗口撤去装饰，奇数预算仍只画完整单行条目', () => {
  const window = paneWindow(100, -1, 0, 12);
  expect(window.listRows).toBe(8);
  expect(window.capacity).toBe(8);
  expect(window.footerTop + window.footerRows).toBe(12);
  expect(paneWindow(100, -1, 0, 5).headerRows).toBe(1);
  expect(paneWindow(100, -1, 0, 5).capacity).toBe(2);
  expect(paneWindow(100, -1, 0, 5).controlsRows).toBe(1);
});

test('有长请求才预留三行，短窗口优先目录与操作', () => {
  const long = paneWindow(100, -1, 0, 20, true);
  expect(long.headerRows).toBe(2);
  expect(long.listRows).toBe(13);
  expect(long.previewRows).toBe(3);
  expect(long.footerTop).toBe(18);
  expect(long.footerTop + long.footerRows).toBe(20);
  expect(paneWindow(100, -1, 0, 20).listRows).toBe(16);
  expect(paneWindow(100, -1, 0, 11, true).previewRows).toBe(0);
  expect(paneWindow(100, -1, 0, 12, true).listRows).toBe(5);
});

test('有限矩阵中全部窗口和固定区均在行预算内', () => {
  for (let rows = 0; rows <= 61; rows += 1) {
    for (const count of [0, 1, 2, 7, 100]) {
      for (const start of [undefined, -10, 0, 5, 1000]) {
        for (const hasPreview of [false, true]) {
          const window = paneWindow(count, count - 1, start, rows, hasPreview);
          expect(window.headerRows + window.listRows + window.previewRows + window.footerRows).toBe(rows);
          expect(window.end).toBeLessThanOrEqual(count);
          expect(window.start).toBeGreaterThanOrEqual(0);
          expect(window.end - window.start).toBeLessThanOrEqual(window.capacity);
          expect(window.footerTop + window.footerRows).toBe(rows);
          if (window.previewRows) expect(window.listRows).toBeGreaterThanOrEqual(5);
        }
      }
    }
  }
  expect(paneWindow(2, 1, undefined, -1).rows).toBe(0);
  expect(paneWindow(2, 1, undefined, Number.POSITIVE_INFINITY).rows).toBe(0);
});
