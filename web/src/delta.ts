import type { Feed } from "./feed";

type Column = Exclude<keyof Feed, "taken" | "taxTimes" | "ids">;
/** Columns whose changes send only the middle of each list, as order depth mostly stays put. Lists every column. */
const SHORTENED: Record<Column, boolean> = { bids: false, asks: false, sells: false, buys: false, bidLevels: true, askLevels: true, bidsNear: false, asksNear: false };
const COLUMNS = Object.keys(SHORTENED) as Column[];

/** What changed since the prices taken at `from`. Each column has the gaps between changed items, then their new values. */
export interface Step {
  from: number;
  taken: number;
  taxTimes: number;
  columns: Partial<Record<Column, [gaps: number[], values: unknown[]]>>;
}
export interface Changes {
  steps: Step[];
  /** Of the feed after the last step, as JSON. */
  checksum: number;
}

export function checksum(text: string) {
  let sum = 0;
  for (let at = 0; at < text.length; at++) sum = (Math.imul(sum, 31) + text.charCodeAt(at)) | 0;
  return sum;
}

const isSame = (a: unknown, b: unknown) => a === b || (Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((value, at) => value === b[at]));

/** [values kept at the start, values kept at the end, ...new values between them] */
function shorten(before: number[], after: number[]) {
  const most = Math.min(before.length, after.length);
  let start = 0, end = 0;
  while (start < most && before[start] === after[start]) start++;
  while (end < most - start && before[before.length - 1 - end] === after[after.length - 1 - end]) end++;
  return [start, end, ...after.slice(start, after.length - end)];
}
const lengthen = (before: number[], [start, end, ...middle]: number[]) => [...before.slice(0, start), ...middle, ...before.slice(before.length - end!)];

/** Null when the list of items changed, which only a full copy can carry. */
export function diff(before: Feed, after: Feed): Step | null {
  if (!isSame(before.ids, after.ids)) return null;
  const columns: Step["columns"] = {};
  for (const column of COLUMNS) {
    const gaps: number[] = [], values: unknown[] = [];
    let last = 0;
    after[column].forEach((value, at) => {
      const old = before[column][at];
      if (isSame(old, value)) return;
      gaps.push(at - last);
      values.push(SHORTENED[column] ? shorten(old as number[], value as number[]) : value);
      last = at;
    });
    if (gaps.length) columns[column] = [gaps, values];
  }
  return { from: before.taken, taken: after.taken, taxTimes: after.taxTimes, columns };
}

/** A new feed with the steps applied. Throws unless the result is exactly the server's, so moments never mix. */
export function patch(feed: Feed, { steps, checksum: expected }: Changes): Feed {
  const next: Feed = { ...feed };
  for (const { from, taken, taxTimes, columns } of steps) {
    if (from !== next.taken) throw new Error(`Changes since ${from} don't follow prices taken at ${next.taken}`);
    for (const column of COLUMNS) {
      const changed = columns[column];
      if (!changed) continue;
      const [gaps, values] = changed, list: unknown[] = [...next[column]];
      let at = 0;
      gaps.forEach((gap, index) => {
        at += gap;
        list[at] = SHORTENED[column] ? lengthen(list[at] as number[], values[index] as number[]) : values[index];
      });
      (next as unknown as Record<Column, unknown[]>)[column] = list;
    }
    next.taken = taken;
    next.taxTimes = taxTimes;
  }
  if (checksum(JSON.stringify(next)) !== expected) throw new Error("The changes don't add up to the server's prices");
  return next;
}
