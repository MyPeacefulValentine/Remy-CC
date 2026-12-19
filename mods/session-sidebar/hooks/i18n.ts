import { language, python } from './runtime';

export const runtime = { language, python };

export function tr(zh: string, en: string): string {
  return runtime.language === 'en' ? en : zh;
}

export function requestCount(count: number): string {
  return tr(`${count} 条请求`, `${count} request${count === 1 ? '' : 's'}`);
}
