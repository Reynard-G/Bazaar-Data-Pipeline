import { computed, nextTick, reactive, ref, shallowRef, watch } from "vue";
import fills from "./fills.json";
import frozen from "./frozen.json";
import { atPrice, findItems, highestBuy, makePlan, movedMarket, withTotals, type Approach, type Flip, type Group, type Market, type PlacedOrder, type Trip } from "./planner";
import moves from "./preview-moves.json";

export const APPROACHES: Record<Approach, string> = { steady: "Balanced", npc: "NPC only", profit: "Highest profit" };
export const GROUPS: Record<Group, { title: string; text: string }> = {
  buy: { title: "Buy these", text: "Biggest profit first" },
  next: { title: "Next in line", text: "Fine flips that didn’t fit, or make too little to need a slot" },
  avoid: { title: "Leave alone", text: "The price jumped recently, or a price drop would cost more than you’d make" },
};
export type SortKey = "name" | "buy" | "sell" | "units" | "likely" | "cost" | "margin" | "expected";

// Prices. The page holds the market it loaded until the player asks for a newer one.
const loaded = { ...frozen, fills } as unknown as Market, newer = movedMarket(loaded, moves, 20), MINUTE = 6e4;
export const market = shallowRef<Market>(loaded);
const previous = shallowRef<Market | null>(null);
/** Preview only: which moment of a session to show. Live data replaces this with a clock and a connection state. */
export const moment = ref<"loaded" | "later" | "stopped">("loaded");
const time = computed(() => (moment.value === "loaded" ? loaded.taken : newer.taken) + 1e4);
const priceAge = computed(() => time.value - market.value.taken);
// After 5 minutes, 27% of top buy orders had been outbid, on average over 2026-12-01 to 14.
const pricesAreOld = computed(() => priceAge.value >= 5 * MINUTE);
const canUpdate = computed(() => moment.value === "later" && market.value !== newer);
function updatePrices() {
  previous.value = market.value;
  checkedPrices.clear();
  market.value = newer;
}
watch(moment, () => {
  previous.value = null;
  market.value = loaded;
});

export const trip = reactive<Trip>({ coins: 1000, slots: 21, hours: 10 });
export const usualOnly = ref(false);
export const pickedId = ref<string | null>(null);
export const range = ref(30);
export const sortKey = ref<SortKey | null>(null);
const placed = reactive(new Map<string, PlacedOrder>());
const skipped = reactive(new Set<string>());
const checkedPrices = reactive(new Map<string, number>());
const ownChoice = ref<Approach | null>(null);

// Placed orders the plan works around. Placing one must not reshuffle the rest, so this only catches up when something else remakes the plan.
const pinned = shallowRef(new Map<string, PlacedOrder>());
const remakePlan = () => (pinned.value = new Map(placed));
watch([market, trip, skipped, usualOnly, ownChoice], remakePlan, { deep: true, flush: "sync" });

const made = computed(() => {
  const items = findItems(market.value, trip);
  return (Object.keys(APPROACHES) as Approach[]).map((approach) => makePlan(approach, items, trip, { skipped, placed: pinned.value, usualOnly: usualOnly.value }));
});
// A price typed from the game changes that order only, for the same reason.
const plans = computed(() =>
  made.value.map((plan) => withTotals({ ...plan, chosen: plan.chosen.map((flip) => placed.get(flip.id) ?? (checkedPrices.has(flip.id) ? atPrice(flip, checkedPrices.get(flip.id)!) : flip)) })),
);
// Judged on the plans as made, so typing or placing a price can't switch the approach on screen.
const best = computed(() => plans.value[made.value.indexOf(made.value.reduce((a, b) => (b.low > a.low ? b : a)))]!);
const shown = computed(() => plans.value.find((plan) => plan.approach === ownChoice.value) ?? best.value);
const approach = computed<Approach>({ get: () => shown.value.approach, set: (value) => (ownChoice.value = value) });
const flips = computed(() => [...shown.value.chosen, ...shown.value.rest]);
const picked = computed(() => flips.value.find((flip) => flip.id === pickedId.value) ?? null);
const current = computed(() => picked.value ?? flips.value[0] ?? null);
const position = computed(() => shown.value.chosen.findIndex((flip) => flip.id === current.value?.id));

const limit = (flip: Flip) => highestBuy(flip, shown.value.approach);
const isOverLimit = (flip: Flip) => !placed.has(flip.id) && flip.group === "buy" && flip.buy > limit(flip);
const topBuy = (id: string) => market.value.book[id]?.[0][0]?.[0] ?? 0;
const isOutbid = (flip: Flip) => placed.has(flip.id) && topBuy(flip.id) > flip.buy;
/** The buy price before the last update, when it changed. */
function oldPrice(flip: Flip) {
  const quoted = (from: Market | null) => from?.flips.find((quote) => quote.id === flip.id)?.buy;
  const before = quoted(previous.value);
  return before && !placed.has(flip.id) && before !== quoted(market.value) ? before : null;
}
function checkPrice(flip: Flip, buy: number) {
  checkedPrices.set(flip.id, Math.round(buy * 10) / 10);
}

function ordered(list: Flip[]) {
  const key = sortKey.value;
  if (!key) return list;
  return [...list].sort((a, b) => (key === "name" ? a.name.localeCompare(b.name) : (b[key] ?? -Infinity) - (a[key] ?? -Infinity)));
}
const groups = computed(() =>
  (Object.keys(GROUPS) as Group[]).map((id) => ({ id, ...GROUPS[id], flips: ordered(flips.value.filter((flip) => flip.group === id)) })).filter((group) => group.flips.length),
);
const sortBy = (key: SortKey) => (sortKey.value = sortKey.value === key ? null : key);

const neighbour = (id: string, by: number) => shown.value.chosen[shown.value.chosen.findIndex((flip) => flip.id === id) + by]?.id;
function step(by: number) {
  if (current.value) pickedId.value = neighbour(current.value.id, by) ?? current.value.id;
}
function place(flip: Flip) {
  const following = shown.value.chosen.slice(position.value + 1).find((other) => !placed.has(other.id))?.id;
  placed.set(flip.id, { ...flip, placedAt: time.value });
  checkedPrices.delete(flip.id);
  cleared.value = null;
  pickedId.value = following ?? flip.id;
}
/** The player has claimed this order in game, so its slot and coins are free again. */
function collect(id: string) {
  const list = shown.value.chosen.filter((flip) => placed.has(flip.id)).map((flip) => flip.id), at = list.indexOf(id);
  placed.delete(id);
  remakePlan();
  pickedId.value = list[at + 1] ?? list[at - 1] ?? null;
}
/** What the last "Start new trip" removed, so it can be undone. */
const cleared = shallowRef<{ placed: [string, PlacedOrder][]; skipped: string[] } | null>(null);
function setOrders(orders: Iterable<[string, PlacedOrder]>, skips: Iterable<string>) {
  placed.clear();
  skipped.clear();
  checkedPrices.clear();
  for (const [id, order] of orders) placed.set(id, order);
  for (const id of skips) skipped.add(id);
  remakePlan();
}
function startNewTrip() {
  cleared.value = { placed: [...placed], skipped: [...skipped] };
  setOrders([], []);
  pickedId.value = null;
}
function undoNewTrip() {
  setOrders(cleared.value!.placed, cleared.value!.skipped);
  cleared.value = null;
}
function undoPlaced(id: string) {
  placed.delete(id);
  if (pinned.value.has(id)) remakePlan();
}
function replace(flip: Flip) {
  const listed = Math.round(topBuy(flip.id) * 10 + 1) / 10;
  placed.set(flip.id, { ...atPrice({ ...flip, listed }, listed), placedAt: time.value });
}
function toggleSkipped(id: string) {
  if (skipped.delete(id)) return;
  const following = neighbour(id, 1) ?? neighbour(id, -1) ?? null;
  skipped.add(id);
  pickedId.value = following;
}
const outbidCount = computed(() => [...placed.values()].filter(isOutbid).length);

// Orders and settings stay in this browser, so a reload doesn't lose them.
const SAVE_KEY = "bazaar-flip-planner", ORDER_LIFE = 7 * 864e5;
/** Raise this when the shape below changes. Older saves are then ignored. */
const SAVE_VERSION = 1;
interface Saved {
  version: number;
  taken: number;
  trip: Trip;
  usualOnly: boolean;
  approach: Approach | null;
  skipped: string[];
  placed: PlacedOrder[];
  pinned: PlacedOrder[];
  checkedPrices: [string, number][];
}
const saveFailed = ref(false);
let lastSave: string | null = null;
function snapshot() {
  const saved: Saved = {
    version: SAVE_VERSION, taken: market.value.taken, trip, usualOnly: usualOnly.value, approach: ownChoice.value,
    skipped: [...skipped], placed: [...placed.values()], pinned: [...pinned.value.values()], checkedPrices: [...checkedPrices],
  };
  return JSON.stringify(saved);
}
function save() {
  const text = snapshot();
  if (text === lastSave) return;
  try {
    localStorage.setItem(SAVE_KEY, text);
    lastSave = text;
    saveFailed.value = false;
  } catch {
    saveFailed.value = true;
  }
}
function restore() {
  let saved: Saved | null = null;
  try {
    saved = JSON.parse(localStorage.getItem(SAVE_KEY) ?? "null");
  } catch {
    // Storage is blocked or the save is unreadable, so start fresh.
  }
  if (saved?.version !== SAVE_VERSION) return;
  // Buy orders expire in game after seven days.
  const open = (orders: PlacedOrder[]) => orders.filter((order) => time.value - order.placedAt < ORDER_LIFE).map((order): [string, PlacedOrder] => [order.id, order]);
  Object.assign(trip, saved.trip);
  usualOnly.value = saved.usualOnly;
  ownChoice.value = saved.approach;
  setOrders(open(saved.placed), saved.skipped);
  // The same prices bring back the same plan. Newer ones remake it around the placed orders.
  if (saved.taken !== market.value.taken) return;
  pinned.value = new Map(open(saved.pinned));
  for (const [id, buy] of saved.checkedPrices) checkedPrices.set(id, buy);
}
restore();
watch([market, trip, usualOnly, ownChoice, skipped, placed, pinned, checkedPrices], save, { deep: true });
// Follow changes made in another tab, or the two would overwrite each other's orders.
if (typeof window !== "undefined")
  addEventListener("storage", (event) => {
    if (event.key !== SAVE_KEY) return;
    restore();
    lastSave = snapshot();
  });

export const usePlanner = () => ({
  plans, best, shown, approach, picked, current, position, groups, placed, skipped, outbidCount, checkedPrices, priceAge, pricesAreOld, canUpdate,
  limit, isOverLimit, isOutbid, topBuy, oldPrice, checkPrice, updatePrices, sortBy, step, place, undoPlaced, replace, toggleSkipped,
  collect, cleared, startNewTrip, undoNewTrip, saveFailed,
});

/** On narrow screens a picked item replaces the list, so remember where the list was. */
export function useNarrowDetail(query: string) {
  let listTop = 0;
  watch(pickedId, async (now, before) => {
    if (!matchMedia(query).matches) return;
    if (now && !before) listTop = scrollY;
    await nextTick();
    scrollTo(0, now ? 0 : listTop);
  });
}
