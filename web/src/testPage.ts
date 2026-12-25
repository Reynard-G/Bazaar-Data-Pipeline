import { beforeEach, vi } from "vitest";

export const SAVE = "bazaar-flip-planner", UNREAD = `${SAVE}-unread`, store = new Map<string, string>();
beforeEach(() => {
  store.clear();
  vi.stubGlobal("localStorage", { getItem: (key: string) => store.get(key) ?? null, setItem: (key: string, value: string) => store.set(key, value), removeItem: (key: string) => store.delete(key) });
});

/** Opens the page afresh, as a reload would. */
export async function open() {
  vi.resetModules();
  const planner = await import("./usePlanner"), preview = await import("./preview");
  await planner.load(preview.fetchPrices);
  return { ...preview, ...planner, ...planner.usePlanner() };
}
export type Page = Awaited<ReturnType<typeof open>>;
export const nextUnplaced = (page: Page) => page.shown.value.chosen.find((flip) => !page.placed.has(flip.id))!;
export const changeSave = (change: (saved: any) => void) => {
  const saved = JSON.parse(store.get(SAVE)!);
  change(saved);
  store.set(SAVE, JSON.stringify(saved));
};
