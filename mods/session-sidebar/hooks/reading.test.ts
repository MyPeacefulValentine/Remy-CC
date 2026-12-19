import { expect, test } from 'claude-code/testing';
import { ReadingCapture } from './reading';

test('唯一顶部截断消息且在有效链内时取得独立原消息', () => {
  const capture = new ReadingCapture();
  capture.observe('p', { first: 7, last: 20, of: 40 });
  capture.observe('a', { first: 0, last: 5, of: 6 });
  expect(capture.original(['p', 'a'])).toBe('p');
});
test('消息边界没有顶部截断信息时不按到达顺序猜原位置', () => {
  const capture = new ReadingCapture();
  capture.observe('a', { first: 0, last: 2, of: 3 });
  capture.observe('b', { first: 0, last: 2, of: 3 });
  expect(capture.original(['a', 'b'])).toBe(null);
});
test('多个截断候选不当作原子视口', () => {
  const capture = new ReadingCapture();
  capture.observe('p', { first: 7, last: 20, of: 40 });
  capture.observe('old', { first: 2, last: 8, of: 9 });
  expect(capture.original(['p', 'old'])).toBe(null);
});
test('不在有效链内、移出视口和范围重置都不捕获', () => {
  const capture = new ReadingCapture();
  capture.observe('p', { first: 7, last: 20, of: 40 });
  expect(capture.original(['a'])).toBe(null);
  capture.observe('p', null);
  expect(capture.original(['p'])).toBe(null);
  capture.observe('p', { first: 7, last: 20, of: 40 });
  capture.clear();
  expect(capture.original(['p'])).toBe(null);
});
test('非法和缺失可见行不保留旧候选', () => {
  const capture = new ReadingCapture();
  capture.observe('p', { first: 7, last: 20, of: 40 });
  capture.observe('p', { first: 10, last: 1, of: 4 });
  expect(capture.original(['p'])).toBe(null);
  capture.observe('p', undefined);
  expect(capture.original(['p'])).toBe(null);
});
