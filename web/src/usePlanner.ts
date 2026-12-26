import { computed, nextTick, reactive, ref, shallowRef, watch } from "vue";
import { atPrice, atTax, buyReason, findItems, firstOffer, highestBuy, lowestOffer, makePlan, NPC_LIMIT, npcPrice, recommend, roomLeft, taxed, unitsThatFit, waysToSell, withTotals, type Approach, type Flip, type Group, type Held, type Holding, type Market, type PlacedOrder, type Sale, type Trip, type Way } from "./planner";
import { readSave, SAVE_VERSION, type Saved } from "./saved";

export const APPROACHES: Record<Approach, string> = { steady: "Balanced", npc: "NPC only", profit: "Highest profit" };
export const GROUPS: Record<Group, { title: string; text: string }> = {
  buy: { title: "Buy these", text: "Biggest profit first" },
  next: { title: "Next in line", text: "Fine flips that didn’t fit, or make too little to need a slot" },
  avoid: { title: "Leave alone", text: "The price moved 20% or more recently, or a price drop would cost more than you’d make" },
};
export type SortKey = "name" | "buy" | "sell" | "units" | "likely" | "cost" | "margin" | "expected";

const MINUTE = 6e4, DAY = 864e5;
/** Prices, and the server's time when it sent them. */
export interface Answer {
  market: Market;
  now: number;
}
const nothingYet: Market = { taken: 0, dates: [], flips: [], history: {}, asks: {}, book: {}, taxTimes: 1, kept: 1, fills: { first_day: "", last_day: "", hours: [], averages: { buy: noFill(), sell: noFill(), npc: noFill() }, items: {} } };
function noFill() {
  return { nothing: [], everything: [], share: [] };
}

// Prices. New ones go on screen as they arrive.
export const status = ref<"loading" | "ready" | "failed">("loading");
export const quotes = shallowRef<Market>(nothingYet);
/** The player's Bazaar Flipper level, which lowers the sale tax. */
export const flipperLevel = ref(1);
export const market = computed(() => taxed(quotes.value, flipperLevel.value));
const previous = shallowRef<Market | null>(null);
// Runs from the server's time, because a wrong clock on the player's computer would show wrong ages.
const time = ref(0);
let serverAhead = 0;
const tick = () => (time.value = Date.now() + serverAhead);
setInterval(tick, 5000);
function setClock(now: number) {
  serverAhead = now - Date.now();
  tick();
}
const priceAge = computed(() => time.value - market.value.taken);
// After 5 minutes, 27% of top buy orders had been outbid, on average over 2026-12-01 to 14.
const pricesAreOld = computed(() => priceAge.value >= 5 * MINUTE);
const age = computed(() => {
  const minutes = Math.round(priceAge.value / MINUTE);
  return priceAge.value < MINUTE ? "just now" : `${minutes} ${minutes === 1 ? "minute" : "minutes"} ago`;
});
/** Why the page can't look for newer prices, and how to try again. Set by the live source. */
export const checks = shallowRef<{ failed: boolean; retry: () => void }>({ failed: false, retry: () => {} });
export function receive({ market, now }: Answer) {
  setClock(now);
  if (market.taken <= quotes.value.taken) return;
  onScreen.value = current.value;
  // A price typed from the game stands until the listed one moves, or while its item is still open.
  for (const id of checkedPrices.keys()) if (id !== onScreen.value?.id && market.book[id]?.[0][0]?.[0] !== quotes.value.book[id]?.[0][0]?.[0]) checkedPrices.delete(id);
  previous.value = quotes.value;
  quotes.value = market;
}
/** Opens the page on the prices it fetches, or shows why it can't. */
export async function load(fetchPrices: () => Promise<Answer>) {
  if (status.value === "failed") status.value = "loading";
  try {
    const { market, now } = await fetchPrices(), isFirst = quotes.value === nothingYet;
    if (!market.flips.length) throw new Error("The server sent no items");
    setClock(now);
    previous.value = null;
    quotes.value = market;
    if (isFirst) restore();
    status.value = "ready";
  } catch (error) {
    console.warn("Couldn’t load prices.", error);
    status.value = "failed";
  }
}

export const trip = reactive<Trip>({ coins: 1000, slots: 21 });
export const usualOnly = ref(true);
export const pickedId = ref<string | null>(null);
export const view = ref<"buy" | "sell" | "map">("buy");
/** The item picked in the Sell list. */
export const pickedKey = ref<string | null>(null);
export const range = ref(30);
export const sortKey = ref<SortKey | null>(null);
const placed = reactive(new Map<string, PlacedOrder>());
const skipped = reactive(new Set<string>());
const checkedPrices = reactive(new Map<string, number>());
/** How many units the player typed for orders not placed yet. */
const checkedUnits = reactive(new Map<string, number>());
const ownChoice = ref<Approach | null>(null);
const holdings = reactive(new Map<string, Holding>());
const sales = shallowRef<Sale[]>([]);

// Placed orders the plan works around. Placing one must not reshuffle the rest, so this only catches up when something else remakes the plan.
const pinned = shallowRef(new Map<string, PlacedOrder>());
const held = shallowRef<Held>({ slots: 0, coins: 0, npcSales: 0, offers: 0 });
function remakePlan() {
  pinned.value = new Map([...placed].map(([id, order]) => [id, atTax(order, market.value.kept)]));
  held.value = whatIsHeld();
}
watch([market, trip, skipped, usualOnly, ownChoice], remakePlan, { deep: true, flush: "sync" });

// The NPC limit starts over at midnight UTC.
const isToday = (at: number) => Math.floor(at / DAY) === Math.floor(time.value / DAY);
const npcReset = computed(() => (Math.floor(time.value / DAY) + 1) * DAY);
const npcSoldToday = computed(() => sales.value.reduce((total, sale) => total + (sale.way === "npc" && isToday(sale.soldAt) ? sale.units * sale.each : 0), 0));
function whatIsHeld(): Held {
  const unsold = [...holdings.values()], total = (value: (holding: Holding) => number) => unsold.reduce((sum, holding) => sum + value(holding), 0);
  return {
    slots: unsold.filter((holding) => holding.way === "offer").length,
    coins: total((holding) => holding.units * holding.order.buy),
    offers: total((holding) => (holding.way === "offer" ? holding.units * (holding.asking ?? firstOffer(market.value, holding.order.id) ?? holding.order.sell) : 0)),
    // Leaves out today's sales, because an order left up for a day is sold after the limit starts over.
    npcSales: total((holding) => (holding.way === "npc" ? holding.units * (npcPrice(market.value, holding.order) ?? 0) : 0)),
  };
}

const madePlans = computed(() => {
  const items = findItems(market.value, trip);
  return (Object.keys(APPROACHES) as Approach[]).map((approach) => makePlan(approach, items, trip, { skipped, placed: pinned.value, usualOnly: usualOnly.value, held: held.value }));
});
// A price typed from the game changes that order only, for the same reason.
const plans = computed(() =>
  madePlans.value.map((plan) => withTotals({
    ...plan,
    chosen: plan.chosen.map((flip) => (placed.has(flip.id) ? atTax(placed.get(flip.id)!, market.value.kept) : atTypedUnits(atTypedPrice(flip)))),
    rest: plan.rest.map((flip) => atTypedUnits(sizedToFit(atTypedPrice(flip)))),
  })),
);
const atTypedPrice = (flip: Flip) => (checkedPrices.has(flip.id) ? atPrice(flip, checkedPrices.get(flip.id)!) : flip);
const room = computed(() => roomLeft(trip, held.value, [...placed.values()]));
/** The most units the estimates cover and placed orders leave room for. */
function mostUnits(flip: Flip) {
  const units = flip.exits.find((sale) => sale.exit === flip.exit)?.units ?? flip.units;
  return Math.max(1, unitsThatFit({ ...flip, units }, room.value));
}
const atTypedUnits = (flip: Flip) => (checkedUnits.has(flip.id) ? atPrice({ ...flip, units: Math.min(checkedUnits.get(flip.id)!, mostUnits(flip)) }, flip.buy) : flip);
const madePlan = computed(() => madePlans.value.find((plan) => plan.approach === shown.value.approach)!);
const suggestedUnits = (flip: Flip) => madePlan.value.chosen.find((other) => other.id === flip.id)?.units ?? mostUnits(flip);
/** Coins in placed orders and unsold items. */
const usedCoins = computed(() => [...placed.values()].reduce((total, order) => total + order.cost, held.value.coins));
/** Whether an item outside the plan can be placed beside the orders already placed. The plan gives way to it. */
const fits = (flip: Flip) => room.value.slots > 0 && unitsThatFit(flip, room.value) >= 1;
const sizedToFit = (flip: Flip) => (fits(flip) ? atPrice({ ...flip, units: unitsThatFit(flip, room.value) }, flip.buy) : flip);
// Judged on the plans as made, so typing or placing a price can't switch the approach on screen.
const best = computed(() => plans.value[madePlans.value.indexOf(recommend(madePlans.value, trip))]!);
const shown = computed(() => plans.value.find((plan) => plan.approach === ownChoice.value) ?? best.value);
const approach = computed<Approach>({ get: () => shown.value.approach, set: (value) => (ownChoice.value = value) });
const flips = computed(() => [...shown.value.chosen, ...shown.value.rest]);
/** The item that was open when prices last changed. It stays open, even once it is no longer a flip. */
const onScreen = shallowRef<Flip | null>(null);
watch([trip, skipped, usualOnly, ownChoice, pickedId], () => (onScreen.value = null), { deep: true, flush: "sync" });
const find = (id: string | null | undefined) => flips.value.find((flip) => flip.id === id) ?? (onScreen.value?.id === id ? onScreen.value : null);
const picked = computed(() => find(pickedId.value) ?? null);
const current = computed(() => picked.value ?? find(onScreen.value?.id) ?? flips.value[0] ?? null);
/** False once new prices make an open item a flip no more. */
const isListed = (flip: Flip) => flips.value.some((other) => other.id === flip.id);
const inPlan = computed(() => shown.value.chosen.some((flip) => flip.id === current.value?.id));

const limit = (flip: Flip) => highestBuy(flip, shown.value.approach);
const isOverLimit = (flip: Flip) => !placed.has(flip.id) && (flip.group === "buy" || checkedPrices.has(flip.id)) && flip.buy > limit(flip);
const topBuy = (id: string) => market.value.book[id]?.[0][0]?.[0] ?? 0;
/** False once an item has left the market data, when nothing can be said about rival orders. */
const hasPrice = (id: string) => id in market.value.book;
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

function checkUnits(flip: Flip, units: number) {
  checkedUnits.set(flip.id, Math.round(units));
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

function place(flip: Flip) {
  const planned = madePlan.value.chosen.find((other) => other.id === flip.id)?.units ?? 0;
  placed.set(flip.id, { ...flip, group: "buy", why: buyReason(flip), placedAt: time.value });
  checkedPrices.delete(flip.id);
  checkedUnits.delete(flip.id);
  skipped.delete(flip.id);
  cleared.value = null;
  if (flip.units > planned) remakePlan();
  pickedId.value = flip.id;
}
/** The player has claimed this order in game. What they got moves to the Sell list, and the rest frees its coins. */
function collect(id: string, units = placed.get(id)!.units) {
  const list = shown.value.chosen.filter((flip) => placed.has(flip.id)).map((flip) => flip.id), at = list.indexOf(id), order = placed.get(id)!;
  placed.delete(id);
  if (units > 0) {
    const used = new Set([...holdings.keys(), ...sales.value.map((sale) => sale.holding.key)]);
    let lot = 1;
    while (used.has(`${id}/${lot}`)) lot++;
    holdings.set(`${id}/${lot}`, { key: `${id}/${lot}`, order, units, way: order.exit, asking: null, listedAt: null });
  }
  cleared.value = null;
  remakePlan();
  pickedId.value = list[at + 1] ?? list[at - 1] ?? null;
  if (pickedId.value || !holdings.size) return;
  pickedKey.value = null;
  view.value = "sell";
}

// Selling. Items still to list come first, then the offers waiting for buyers.
const ready = computed(() => [...holdings.values()].filter((holding) => holding.listedAt === null));
const listed = computed(() => [...holdings.values()].filter((holding) => holding.listedAt !== null));
const toSell = computed(() => [...ready.value, ...listed.value]);
const pickedHolding = computed(() => holdings.get(pickedKey.value ?? "") ?? null);
const holding = computed(() => pickedHolding.value ?? toSell.value[0] ?? null);
const routesOf = (from: Holding) => waysToSell(market.value, from, NPC_LIMIT - npcSoldToday.value);
const routes = computed(() => (holding.value ? routesOf(holding.value) : []));
const routeOf = (from: Holding) => routesOf(from).find((route) => route.way === from.way) ?? null;
const isUndercut = ({ order, asking, listedAt }: Holding) => listedAt !== null && (lowestOffer(market.value, order.id) ?? Infinity) < asking!;
const undercutCount = computed(() => listed.value.filter(isUndercut).length);
const lowest = (from: Holding) => lowestOffer(market.value, from.order.id);
const nextOffer = (from: Holding) => firstOffer(market.value, from.order.id);
const change = (key: string, changes: Partial<Holding>) => holdings.set(key, { ...holdings.get(key)!, ...changes });
const nextToSell = (key: string, list: Holding[]) => {
  const at = list.findIndex((other) => other.key === key);
  return (list[at + 1] ?? list[at - 1])?.key;
};
function stepToSell(by: number) {
  pickedKey.value = toSell.value[toSell.value.findIndex((other) => other.key === holding.value?.key) + by]?.key ?? pickedKey.value;
}
function chooseWay(key: string, way: Way) {
  change(key, { way, asking: null });
  remakePlan();
}
/** The player's sell offer is up in game at this price. */
function list(key: string, price: number) {
  const from = holdings.get(key)!, isNew = from.listedAt === null, next = nextToSell(key, ready.value);
  change(key, { asking: Math.round(price * 10) / 10, listedAt: time.value, startedLowest: hasPrice(from.order.id) && price < (lowest(from) ?? Infinity) });
  cleared.value = null;
  pickedKey.value = (isNew && next) || key;
}
const unlist = (key: string) => change(key, { asking: null, listedAt: null });
function sell(key: string, units = holdings.get(key)!.units) {
  const from = holdings.get(key)!, route = routeOf({ ...from, units })!, next = nextToSell(key, toSell.value);
  sales.value = [{ holding: from, units: route.units, way: route.way, price: route.price, each: route.each, soldAt: time.value }, ...sales.value];
  if (route.units < from.units) change(key, { units: from.units - route.units });
  else {
    holdings.delete(key);
    pickedKey.value = pickedKey.value && (next ?? null);
  }
  cleared.value = null;
  remakePlan();
}
function undoSale(sale: Sale) {
  const { key } = sale.holding;
  sales.value = sales.value.filter((other) => other !== sale);
  holdings.set(key, { ...sale.holding, units: (holdings.get(key)?.units ?? 0) + sale.units });
  remakePlan();
}
const canUndoCollected = ({ key, order }: Holding) => !placed.has(order.id) && !sales.value.some((sale) => sale.holding.key === key);
function undoCollected(key: string) {
  const { order } = holdings.get(key)!;
  pickedKey.value = null;
  holdings.delete(key);
  placed.set(order.id, order);
  remakePlan();
}
const profitOf = (sale: Sale) => sale.units * (sale.each - sale.holding.order.buy);
const tripSales = computed(() => sales.value.filter((sale) => !sale.earlier));
const made = computed(() => tripSales.value.reduce((total, sale) => total + profitOf(sale), 0));

/** What the last "Start new trip" removed, so it can be undone. */
const cleared = shallowRef<{ placed: [string, PlacedOrder][]; skipped: string[]; sales: Sale[] } | null>(null);
function setOrders(orders: Iterable<[string, PlacedOrder]>, skips: Iterable<string>) {
  placed.clear();
  skipped.clear();
  checkedPrices.clear();
  checkedUnits.clear();
  for (const [id, order] of orders) placed.set(id, order);
  for (const id of skips) skipped.add(id);
  remakePlan();
}
function startNewTrip() {
  cleared.value = { placed: [...placed], skipped: [...skipped], sales: sales.value };
  sales.value = sales.value.map((sale) => ({ ...sale, earlier: true }));
  setOrders([], []);
  pickedId.value = null;
}
function undoNewTrip() {
  sales.value = cleared.value!.sales;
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
  if (!skipped.delete(id)) skipped.add(id);
  pickedId.value = id;
}
const outbidCount = computed(() => [...placed.values()].filter(isOutbid).length);

// Orders and settings stay in this browser, so a reload doesn't lose them.
const SAVE_KEY = "bazaar-flip-planner", WEEK = 7 * DAY;
/** Holds a save that couldn't all be read, until the player has checked their orders in game. */
const UNREAD_KEY = `${SAVE_KEY}-unread`;
const ordersMissing = ref(false);
let unread: string | null = null;
function forgetMissing() {
  unread = null;
  localStorage.removeItem(UNREAD_KEY);
  ordersMissing.value = false;
}
const saveFailed = ref(false);
let lastSave: string | null = null;
function snapshot() {
  const saved: Saved = {
    version: SAVE_VERSION, taken: market.value.taken, trip, usualOnly: usualOnly.value, flipperLevel: flipperLevel.value, approach: ownChoice.value,
    skipped: [...skipped], placed: [...placed.values()], pinned: [...pinned.value.values()], checkedPrices: [...checkedPrices], checkedUnits: [...checkedUnits],
    holdings: [...holdings.values()], sales: sales.value,
  };
  return JSON.stringify(saved);
}
// Newer prices alone aren't written, or other tabs would read the save and drop what was typed there.
const withoutTaken = (text: string | null) => text?.replace(/"taken":\w+,/, "");
function save() {
  const text = snapshot();
  if (withoutTaken(text) === withoutTaken(lastSave)) return;
  try {
    // First, so that a save is never replaced without a copy.
    if (unread !== null) localStorage.setItem(UNREAD_KEY, unread);
    unread = null;
    localStorage.setItem(SAVE_KEY, text);
    lastSave = text;
    saveFailed.value = false;
  } catch {
    saveFailed.value = true;
  }
}
function restore() {
  let text: string | null = null;
  try {
    text = localStorage.getItem(SAVE_KEY);
    ordersMissing.value = localStorage.getItem(UNREAD_KEY) !== null;
  } catch {
    // Storage is blocked, so start fresh.
  }
  if (text === null) return;
  const { saved, isComplete } = readSave(text);
  unread = isComplete ? null : text;
  if (!isComplete) ordersMissing.value = true;
  if (!saved) return;
  // Buy orders expire in game after seven days.
  const open = (orders: PlacedOrder[]) => orders.filter((order) => time.value - order.placedAt < WEEK).map((order): [string, PlacedOrder] => [order.id, order]);
  Object.assign(trip, saved.trip);
  usualOnly.value = saved.usualOnly;
  flipperLevel.value = saved.flipperLevel;
  ownChoice.value = saved.approach;
  holdings.clear();
  for (const unsold of saved.holdings) holdings.set(unsold.key, unsold);
  sales.value = saved.sales.filter((sale) => time.value - sale.soldAt < WEEK);
  setOrders(open(saved.placed), saved.skipped);
  // The same prices bring back the same plan. Newer ones remake it around the placed orders.
  if (saved.taken !== market.value.taken) return;
  pinned.value = new Map(open(saved.pinned));
  for (const [id, buy] of saved.checkedPrices) checkedPrices.set(id, buy);
  for (const [id, units] of saved.checkedUnits) checkedUnits.set(id, units);
}
watch([market, trip, usualOnly, flipperLevel, ownChoice, skipped, placed, pinned, checkedPrices, checkedUnits, holdings, sales], save, { deep: true });
// Follow changes made in another tab, or the two would overwrite each other's orders.
if (typeof window !== "undefined")
  addEventListener("storage", (event) => {
    if (event.key !== SAVE_KEY || quotes.value === nothingYet) return;
    restore();
    lastSave = snapshot();
  });

export const usePlanner = () => ({
  plans, best, shown, approach, picked, current, inPlan, fits, usedCoins, npcSoldToday, groups, placed, skipped, outbidCount, checkedPrices, age, pricesAreOld,
  limit, isOverLimit, isOutbid, isListed, hasPrice, topBuy, oldPrice, checkPrice, checkUnits, checkedUnits, mostUnits, suggestedUnits, sortBy, place, undoPlaced, replace, toggleSkipped,
  collect, cleared, startNewTrip, undoNewTrip, saveFailed, ordersMissing, forgetMissing,
  holdings, held, sales, tripSales, made, ready, listed, toSell, holding, pickedHolding, routes, routeOf, isUndercut, undercutCount, lowest, nextOffer, npcReset, stepToSell, chooseWay, list, unlist, sell, undoSale, canUndoCollected, undoCollected, profitOf,
  pick: (key: string) => (pickedKey.value = key),
  askPrice: (key: string, asking: number) => change(key, { asking: Math.round(asking * 10) / 10 }),
});

/** On narrow screens a picked item replaces the list, so remember where the list was. */
export function useNarrowDetail(query: string) {
  let listTop = 0;
  watch(() => (view.value === "sell" ? pickedKey.value : pickedId.value), async (now, before) => {
    if (!matchMedia(query).matches) return;
    if (now && !before) listTop = scrollY;
    await nextTick();
    scrollTo(0, now ? 0 : listTop);
  });
}
