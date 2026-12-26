<script setup lang="ts">
import { RadioGroupItem, RadioGroupRoot, SplitterGroup, SplitterPanel, SplitterResizeHandle, TabsContent, TabsList, TabsRoot, TabsTrigger } from "reka-ui";
import { computed, nextTick, reactive, ref, watch } from "vue";
import CopyValue from "./components/CopyValue.vue";
import FillChances from "./components/FillChances.vue";
import FlipMap from "./components/FlipMap.vue";
import HelpTip from "./components/HelpTip.vue";
import MarginSpark from "./components/MarginSpark.vue";
import NumberBox from "./components/NumberBox.vue";
import OrderBook from "./components/OrderBook.vue";
import RangeToggle from "./components/RangeToggle.vue";
import SellList from "./components/SellList.vue";
import SellPanel from "./components/SellPanel.vue";
import TrendChart from "./components/TrendChart.vue";
import type { Topic } from "./help";
import { about, clock, gain, moved, NPC_LIMIT, NPC_LIMIT_USED, percent, price, saleTax, short, unusualPrice, whole, wholePercent, type Flip, type Group } from "./planner";
import { APPROACHES, checks, flipperLevel, market, pickedId, sortKey, trip, usualOnly, useNarrowDetail, usePlanner, view, type SortKey } from "./usePlanner";

const {
  plans, best, shown, approach, picked, current, inPlan, fits, usedCoins, npcSoldToday, groups, placed, skipped, outbidCount, checkedPrices, age, pricesAreOld,
  limit, isOverLimit, isOutbid, isListed, hasPrice, topBuy, oldPrice, checkPrice, checkUnits, checkedUnits, mostUnits, suggestedUnits, sortBy, place, undoPlaced, replace, toggleSkipped,
  collect, cleared, startNewTrip, undoNewTrip, saveFailed, ordersMissing, forgetMissing,
  held, toSell, tripSales, made, holding, pickedHolding, undercutCount,
} = usePlanner();
useNarrowDetail("(max-width: 900px)");

const columns: { key: SortKey | "to" | "trail"; label: string; help?: Topic }[] = [
  { key: "name", label: "Item" }, { key: "units", label: "Units", help: "units" }, { key: "likely", label: "Likely to get", help: "likely" }, { key: "buy", label: "Buy at" }, { key: "cost", label: "Cost" },
  { key: "to", label: "Sell to", help: "sellTo" }, { key: "sell", label: "Sell at" }, { key: "margin", label: "Margin", help: "margin" }, { key: "trail", label: "Last 30 days", help: "trail" },
  { key: "expected", label: "Expected profit", help: "expected" },
];
const unestimated = computed(() => shown.value.chosen.filter((flip) => flip.expected === null).length);
const overspent = computed(() => usedCoins.value - trip.coins * 1e6);
const keptSlots = computed(() => (held.value.slots ? ` ${held.value.slots} of your ${trip.slots} slots ${held.value.slots === 1 ? "is" : "are"} kept for sell offers.` : ""));
/** How many units the player got from the placed order on screen. */
const got = ref(0);
watch(() => [current.value?.id, current.value?.units], () => (got.value = current.value?.units ?? 0), { immediate: true });

const folded = reactive(new Set<Group>(["avoid"]));
const fold = (id: Group) => folded.delete(id) || folded.add(id);
const rows = computed(() => groups.value.flatMap((group) => (folded.has(group.id) ? [] : group.flips)));
async function moveRow(by: number) {
  const next = rows.value[rows.value.findIndex((flip) => flip.id === current.value?.id) + by];
  if (!next) return;
  pickedId.value = next.id;
  await nextTick();
  document.querySelector(".grid tr[aria-selected=true]")?.scrollIntoView({ block: "nearest" });
}
const awayFromUsual = (by: number) => `${wholePercent(Math.abs(by))} ${by > 0 ? "above" : "below"} usual`;
// A sell offer that already moved 20% is left alone, so that reason comes first.
const unusual = computed(() => current.value && !(current.value.exit === "offer" && current.value.move) && unusualPrice(market.value, current.value));
function limitText(flips: Flip[]) {
  const waiting = flips.filter((flip) => flip.why === NPC_LIMIT_USED);
  if (!waiting.length) return "";
  return waiting.some(fits) ? ". NPC flips here fit if you skip others that sell to an NPC." : ". What you’ve placed or still have to sell uses up the NPC limit.";
}
function note(flip: Flip): { text: string; warn?: boolean } {
  if (!hasPrice(flip.id)) return { text: "No current price", warn: true };
  if (isOutbid(flip)) return { text: `Outbid, top order is ${price(topBuy(flip.id))}`, warn: true };
  if (placed.has(flip.id)) return { text: `Placed at ${price(flip.buy)}` };
  if (isOverLimit(flip)) return { text: "Over the price limit", warn: true };
  // Most of a group can share this reason, so the heading says it once.
  if (flip.why === NPC_LIMIT_USED) return { text: "" };
  if (flip.group !== "buy") return { text: flip.why };
  if (flip.expected === null) return { text: "No estimate at this price" };
  const loses = flip.low !== null && flip.low <= 0, mayGetNothing = flip.nothing >= 0.2 && `${wholePercent(flip.nothing)} chance of nothing`;
  const change = unusualPrice(market.value, flip), changed = change && `${change.side === "sell" ? "Sell" : "Buy"} price ${awayFromUsual(change.by)}`;
  if (loses || mayGetNothing || changed) return { text: [loses && "Loses if prices drop", changed, mayGetNothing].filter(Boolean).join(", "), warn: loses || change?.warn };
  if (checkedPrices.has(flip.id)) return { text: "Price you entered" };
  if (checkedUnits.has(flip.id)) return { text: "Units you entered" };
  const before = oldPrice(flip);
  return { text: before ? `Was ${price(before)}` : "" };
}
</script>

<template>
  <div class="desk" :class="{ viewing: view === 'sell' ? pickedHolding : picked }">
    <header class="toolbar">
      <NumberBox v-model="trip.coins" label="Coins" unit="million" :min="1" :max="100000" :step="50" />
      <NumberBox v-model="trip.slots" label="Order slots" help="slots" :min="1" :max="28" class="few" />
      <div class="approach">
        <span id="approach-label" class="label">Approach and expected profit<HelpTip topic="approach" /></span>
        <RadioGroupRoot v-model="approach" class="modes" aria-labelledby="approach-label">
          <RadioGroupItem v-for="plan in plans" :key="plan.approach" :value="plan.approach"><b>{{ APPROACHES[plan.approach] }}{{ plan === best ? " (recommended)" : "" }}</b> <span>{{ gain(plan.expected) }}</span></RadioGroupItem>
        </RadioGroupRoot>
      </div>
      <div class="filter">
        <span class="label">Margins<HelpTip topic="usualOnly" /></span>
        <label><input v-model="usualOnly" type="checkbox" />Usual margins only</label>
      </div>
      <div class="freshness" :class="{ old: pricesAreOld }" aria-live="polite">
        <span class="label">Prices<HelpTip topic="prices" /></span>
        <p>{{ clock(market.taken) }}, {{ age }} <template v-if="checks.failed"><b>Can’t check for newer prices</b> <button type="button" class="link" @click="checks.retry">Try again</button></template><b v-else-if="pricesAreOld">No newer prices</b></p>
      </div>
    </header>

    <SplitterGroup direction="vertical" class="panes" auto-save-id="desk">
      <SplitterPanel :default-size="50" :min-size="20" class="upper">
        <TabsRoot v-model="view" class="views">
          <div class="tabs">
            <TabsList aria-label="Views"><TabsTrigger value="buy">Buy</TabsTrigger><TabsTrigger value="sell">Sell{{ toSell.length ? ` (${toSell.length})` : "" }}</TabsTrigger><TabsTrigger value="map">Map</TabsTrigger></TabsList>
            <p class="unofficial">Not affiliated with or endorsed by Hypixel</p>
            <div class="tax" :class="{ raised: market.taxTimes > 1 }">
              <label for="tax">Sale tax<b v-if="market.taxTimes > 1">, {{ market.taxTimes }}× normal</b></label><HelpTip topic="tax" />
              <select id="tax" v-model="flipperLevel"><option v-for="level in [0, 1, 2]" :key="level" :value="level">{{ +(100 * saleTax(level, market.taxTimes)).toFixed(3) }}%, Flipper {{ level }}</option></select>
            </div>
          </div>
          <TabsContent value="buy" class="scroll" tabindex="-1">
            <table class="grid" tabindex="0" aria-label="Flips. Use the up and down arrow keys to move." @keydown.down.self.prevent="moveRow(1)" @keydown.up.self.prevent="moveRow(-1)">
              <thead><tr>
                <th class="tick"><span class="sr">Placed</span></th>
                <th v-for="column in columns" :key="column.key" scope="col" :class="column.key" :aria-sort="sortKey === column.key ? (sortKey === 'name' ? 'ascending' : 'descending') : undefined">
                  <span v-if="column.key === 'to' || column.key === 'trail'">{{ column.label }}</span><button v-else type="button" @click="sortBy(column.key)">{{ column.label }}{{ sortKey === column.key ? " ▾" : "" }}</button><HelpTip v-if="column.help" :topic="column.help" />
                </th>
                <th scope="col" class="note"><span>Note</span></th>
              </tr></thead>
              <tbody v-for="group in groups" :key="group.id">
                <tr class="group"><th colspan="12" scope="rowgroup"><button type="button" :aria-expanded="!folded.has(group.id)" @click="fold(group.id)"><i>{{ folded.has(group.id) ? "▸" : "▾" }}</i>{{ group.title }} <span>{{ group.flips.length }}</span></button><span>{{ group.text }}{{ limitText(group.flips) }}{{ group.id === "buy" && keptSlots ? `.${keptSlots}` : "" }}</span></th></tr>
                <template v-if="!folded.has(group.id)">
                  <tr v-for="flip in group.flips" :key="flip.id" class="row" :aria-selected="flip.id === current?.id" @click="pickedId = flip.id">
                    <td class="tick"><span :class="{ placed: placed.has(flip.id) }">✓</span></td>
                    <td class="name"><i class="key" :class="flip.exit" />{{ flip.name }}<small v-if="note(flip).text" :class="{ warn: note(flip).warn }">{{ note(flip).text }}</small></td>
                    <td class="units">{{ whole(flip.units) }}</td>
                    <td class="likely">{{ about(flip.likely) }}</td>
                    <td class="buy"><i v-if="oldPrice(flip)" class="moved" aria-hidden="true">{{ flip.buy > oldPrice(flip)! ? "▲" : "▼" }}</i>{{ price(flip.buy) }}</td>
                    <td class="cost">{{ short(flip.cost) }}</td>
                    <td class="to"><i class="key" :class="flip.exit" />{{ flip.exit === "npc" ? "NPC" : "Sell offer" }}</td><td class="sell">{{ price(flip.sell) }}</td>
                    <td class="margin">{{ percent(flip.margin) }}</td><td class="trail"><MarginSpark :flip /></td>
                    <td class="expected">{{ gain(flip.expected) }}</td>
                    <td class="note" :class="{ warn: note(flip).warn }">{{ note(flip).text }}</td>
                  </tr>
                </template>
              </tbody>
            </table>
            <p v-if="!shown.chosen.length" class="empty">{{ keptSlots ? `No flips fit beside what you still have to sell.${keptSlots}` : "No flips fit this trip. Try more coins." }}</p>
          </TabsContent>
          <TabsContent value="sell" class="scroll" tabindex="-1"><SellList /></TabsContent>
          <TabsContent value="map" class="scroll pad"><FlipMap /></TabsContent>
        </TabsRoot>
      </SplitterPanel>
      <SplitterResizeHandle class="handle" aria-label="Resize panes" />
      <SplitterPanel :default-size="50" :min-size="20" class="lower">
        <template v-if="view === 'sell'"><SellPanel v-if="holding" /></template>
        <template v-else-if="current">
          <header class="bar">
            <button type="button" class="link back" @click="pickedId = null">Back to list</button>
            <h1>{{ current.name }}</h1>
            <span class="where">{{ inPlan ? "In the plan" : "Not in the plan" }}</span>
            <p v-if="unusual" :class="unusual.warn ? 'alert' : 'where'">{{ unusual.side === "sell" ? "The lowest sell offer" : "The top buy order" }} is {{ awayFromUsual(unusual.by) }}, and that’s new since yesterday. {{ unusual.side === "buy" ? "Orders like this got about half as many units, because the price rose again." : unusual.warn ? "Flips like this earned less." : "Flips like this earned more." }}</p>
            <p v-else-if="current.move" :class="current.exit === 'offer' ? 'alert' : 'where'">{{ moved(current.move) }}. {{ current.exit === "npc" ? "The NPC price stays fixed." : current.move.by > 0 ? "Flips like this earned less after a rise." : "Plans that allowed items like this earned the same or less." }}</p>
            <p class="acts">
              <button v-if="(inPlan && !placed.has(current.id)) || skipped.has(current.id)" type="button" class="press" @click="toggleSkipped(current.id)">{{ skipped.has(current.id) ? "Put back" : "Skip" }}</button>
              <template v-if="placed.has(current.id)"><button type="button" class="press" @click="undoPlaced(current.id)">Undo placed</button><button type="button" class="press" @click="collect(current.id, got)">{{ got ? `Collected ${whole(got)}` : "Got nothing" }}</button></template>
              <button v-else-if="inPlan || fits(current)" type="button" class="press main" @click="place(current)">I placed this</button>
            </p>
          </header>
          <div class="detail">
            <section class="order">
              <div v-if="placed.has(current.id)" class="message" :class="{ warn: isOutbid(current) || !hasPrice(current.id) }">
                <p><b>Placed at {{ price(current.buy) }}</b>, {{ clock(placed.get(current.id)!.placedAt) }}. When you claim it in game, enter how many you got and press Collected.</p>
                <p v-if="!hasPrice(current.id)">This item has no current price here, so check in game whether you’ve been outbid.</p>
                <template v-if="isOutbid(current)">
                  <p>You’ve been outbid. The top order is now {{ price(topBuy(current.id)) }}, so yours waits behind it.
                    <template v-if="topBuy(current.id) + 0.1 > limit(current)">Going higher isn’t worth it.</template></p>
                  <button v-if="topBuy(current.id) + 0.1 <= limit(current)" type="button" class="press" @click="replace(current)">I moved it to {{ price(topBuy(current.id) + 0.1) }}</button>
                </template>
              </div>
              <p v-else-if="!isListed(current)" class="message warn"><b>This is no longer a flip at current prices.</b> The figures here are from just before that.</p>
              <p v-else-if="!inPlan && !fits(current)" class="message">There’s no room for this. What you’ve placed or still have to sell uses up the coins, order slots or limit it needs.</p>
              <p v-else-if="isOverLimit(current)" class="message warn"><b>{{ price(current.buy) }} is too much for this flip.</b> Skip it, or wait for the price to come back under {{ price(limit(current)) }}.</p>
              <p v-else-if="pricesAreOld && !checkedPrices.has(current.id)" class="message warn"><b>This price is {{ age.replace(" ago", "") }} old.</b> Check the top buy order in game and enter the price you’ll use.</p>
              <p v-else-if="oldPrice(current)" class="message"><b>The price changed</b> from {{ price(oldPrice(current)!) }} in the last update.</p>

              <dl>
                <template v-if="!placed.has(current.id)">
                  <dt>Your price<HelpTip topic="yourPrice" /></dt>
                  <dd class="entry"><CopyValue :value="current.buy" label="price" /><NumberBox :key="current.id" :model-value="current.buy" label="Your price" :min="0.1" :max="1e10" :step="0.1" :decimals="1" @update:model-value="checkPrice(current, $event)" /></dd>
                  <template v-if="inPlan || limit(current) >= current.listed"><dt>Don’t pay over<HelpTip topic="limit" /></dt><dd>{{ price(limit(current)) }}</dd></template>
                </template>
                <template v-if="!placed.has(current.id)"><dt>Units<HelpTip topic="units" /></dt><dd v-if="!inPlan && !fits(current)">{{ whole(current.units) }}</dd><dd v-else class="entry"><CopyValue :value="current.units" label="units" /><NumberBox :key="current.id" :model-value="current.units" label="Units" :min="1" :max="mostUnits(current)" :step="Math.max(1, Math.round(mostUnits(current) / 20))" @update:model-value="checkUnits(current, $event)" /></dd>
                  <dd v-if="(inPlan || fits(current)) && current.units !== suggestedUnits(current)" class="across quiet">{{ inPlan ? "The plan suggests" : "The most that fits is" }} {{ whole(suggestedUnits(current)) }}.</dd></template>
                <template v-else>
                  <dt>Units you got</dt><dd class="entry"><span class="outof">of {{ whole(current.units) }}</span><NumberBox :key="current.id" v-model="got" label="Units you got" :min="0" :max="current.units" /></dd>
                  <dd v-if="got < current.units" class="across quiet">Cancel the rest in game, so its slot and coins are free there too.</dd>
                </template>
                <dt>Total cost</dt><dd>{{ short(current.cost) }}</dd>
              </dl>
              <dl>
                <dt>Likely to get<HelpTip topic="likely" /></dt>
                <template v-if="current.likely !== null"><dd>about {{ about(current.likely) }} ({{ wholePercent(current.bought) }})</dd><dd class="across"><FillChances :chances="current" /></dd></template>
                <template v-else><dd>No estimate</dd><dd class="across quiet">Estimates start at {{ price(current.listed) }}, first in line. A lower price waits behind other orders and usually gets less.</dd></template>
              </dl>
              <dl>
                <dt>Sell to<HelpTip topic="sellTo" /></dt><dd><i class="key" :class="current.exit" />{{ current.exit === "npc" ? "An NPC" : "A new sell offer" }}</dd>
                <dt>Sell at</dt><dd>{{ price(current.sell) }}</dd>
                <template v-if="current.exit === 'offer' && current.likely !== null">
                  <dt>Likely to sell<HelpTip topic="likelySales" /></dt><dd>about {{ about(current.likely * current.sold) }} ({{ wholePercent(current.sold) }})</dd>
                  <dd class="across quiet">if your sell offer stays up for a day</dd>
                </template>
                <dt>Expected profit<HelpTip topic="expected" /></dt><dd><template v-if="current.expected !== null"><span class="quiet">if prices hold</span>&nbsp;<b>{{ gain(current.expected) }}</b></template><b v-else>No estimate</b></dd>
              </dl>
              <h3>If every unit fills and sells<HelpTip topic="bestCase" /></h3>
              <dl><dt>At this price</dt><dd>{{ gain(current.profit) }}</dd><dt>After a price drop</dt><dd>{{ gain(current.low) }}</dd></dl>
              <p v-if="current.fall" class="quiet">About one time in ten, this sell price fell {{ percent(-current.fall) }} or more within a day.</p>
            </section>
            <section v-if="hasPrice(current.id)" class="history"><header><h2>Is this margin normal?<HelpTip topic="normal" /></h2><RangeToggle /></header><TrendChart :flip="current" :price-height="115" :margin-height="58" /></section>
            <section v-if="hasPrice(current.id)" class="rivals"><h2>Competing orders<HelpTip topic="book" /></h2><OrderBook :id="current.id" :buying="[current.buy, current.units]" :selling="current.exit === 'offer' ? [current.sell, current.units] : null" /></section>
          </div>
        </template>
      </SplitterPanel>
    </SplitterGroup>

    <footer class="status">
      <span>{{ placed.size }} of {{ shown.chosen.length }} placed<b v-if="outbidCount" class="warn">, {{ outbidCount }} outbid</b><template v-if="unestimated">, {{ unestimated }} not in the expected profit</template><HelpTip topic="placed" />
        <button v-if="cleared || placed.size || skipped.size || tripSales.length" type="button" class="link" @click="cleared ? undoNewTrip() : startNewTrip()">{{ cleared ? "Undo new trip" : "Start new trip" }}</button></span>
      <span v-if="toSell.length || tripSales.length">{{ toSell.length }} to sell<b v-if="undercutCount" class="warn">, {{ undercutCount }} undercut</b><template v-if="tripSales.length">, made {{ gain(made) }}</template></span>
      <span v-if="!market.dates.length" class="warn unsaved">Past prices didn’t load, so nothing can be suggested yet. The page keeps trying.</span>
      <span v-if="saveFailed" class="warn unsaved">Not saved. This browser blocks storage, so a reload loses your orders.</span>
      <span v-if="ordersMissing" class="warn unsaved">Some saved orders may be missing here. Check your orders in game. <button type="button" class="link" @click="forgetMissing">I’ve checked</button></span>
      <span>{{ short(usedCoins) }} of {{ short(trip.coins * 1e6) }} used<b v-if="overspent > 0" class="warn">, {{ short(overspent) }} over</b></span>
      <span class="wide">Sold to NPCs today {{ short(npcSoldToday) }} of {{ short(NPC_LIMIT) }}<HelpTip topic="npcLimit" /></span>
      <span class="wide">Expected profit assumes prices hold, so plan on less</span>
    </footer>
  </div>
</template>

<style>
:root {
  --page: #fff; --ink: #1d1f1e; --soft: #5c615e; --line: #e2e4e2; --edge: #bdc1be; --chrome: #eef0ee; --control: #fff; --hover: #f3f6f4; --select: #d9e9e3; --npc: #2a6fbf; --offer: #d9621f;
  --accent: #17695a; --on-accent: #fff; --focus: #17695a; --warn: #8a4200; --warn-fill: #fdeed8; --note-fill: #eef3f0; color-scheme: light;
}
@media (prefers-color-scheme: dark) {
  :root {
    --page: #1b1e1d; --ink: #e8ebe9; --soft: #a0a8a4; --line: #2c312f; --edge: #454c49; --chrome: #252928; --control: #1b1e1d; --hover: #232826; --select: #24423a; --npc: #4a97ea; --offer: #ec7434;
    --accent: #56b89f; --on-accent: #10211c; --focus: #56b89f; --warn: #ffc07a; --warn-fill: #3f2c14; --note-fill: #252b29; color-scheme: dark;
  }
}
body { background: var(--chrome); }
.desk {
  display: flex; flex-direction: column; height: calc(100vh - var(--above, 0px)); color: var(--ink); font: 13px/1.45 system-ui, "Segoe UI", sans-serif; font-variant-numeric: tabular-nums;

  .label { display: flex; align-items: center; height: 18px; color: var(--soft); font-size: 12px; }
  .warn { color: var(--warn); }
  .link { color: var(--accent); text-decoration: underline; text-underline-offset: 2px; }
  .press { padding: 4px 12px; border: 1px solid var(--edge); border-radius: 3px; background: var(--control); }
  .press:hover:enabled { background: var(--hover); }
  .press.main, .press.main:hover { border-color: var(--accent); background: var(--accent); color: var(--on-accent); font-weight: 600; }
  .number-box { display: inline-flex; border: 1px solid var(--edge); border-radius: 3px; background: var(--control); }
  .number-box:focus-within { border-color: var(--accent); box-shadow: 0 0 0 1px var(--accent); }
  .number-box input { width: 4.2em; min-width: 0; padding: 4px 4px 4px 8px; border: 0; background: none; outline: none; text-align: right; }
  .number-box .unit { align-self: center; padding-right: 7px; color: var(--soft); }
  .number-box button { width: 23px; border-left: 1px solid var(--line); color: var(--soft); text-align: center; }
  .number-box button:hover { background: var(--hover); color: var(--ink); }

  .toolbar { display: flex; flex-wrap: wrap; gap: 8px 20px; padding: 5px 14px 7px; border-bottom: 1px solid var(--edge); background: var(--chrome); }
  /* Keeps the help icons 12px clear of the controls below them. */
  .toolbar .label { align-items: flex-start; height: 20px; }
  .few input { width: 3em !important; }
  .modes { display: flex; }
  .modes button { padding: 4px 12px; border: 1px solid var(--edge); margin-left: -1px; background: var(--control); }
  .modes button:first-child { margin-left: 0; border-radius: 3px 0 0 3px; }
  .modes button:last-child { border-radius: 0 3px 3px 0; }
  .modes button:hover { background: var(--hover); }
  .modes button[data-state=checked] { position: relative; border-color: var(--accent); background: var(--select); }
  .modes b { font-weight: 600; }
  .modes span { margin-left: 5px; color: var(--soft); }
  .modes [data-state=checked] span { color: inherit; }
  .filter label { display: flex; gap: 6px; align-items: center; min-height: 29px; cursor: pointer; }
  .filter input { width: 15px; height: 15px; margin: 0; accent-color: var(--accent); }
  .tax { display: flex; align-items: center; margin-left: auto; padding-bottom: 4px; color: var(--soft); font-size: 12px; }
  .tax select { height: 24px; margin-left: 8px; padding: 0 6px; border: 1px solid var(--edge); border-radius: 3px; background: var(--control); color: var(--ink); font: inherit; }
  .tax.raised { color: var(--warn); }
  .tax.raised select { border-color: var(--warn); }
  .freshness { margin-left: auto; }
  .freshness p { display: flex; gap: 10px; align-items: center; min-height: 29px; }
  .freshness.old { color: var(--warn); }

  .panes { flex: 1; min-height: 0; }
  .upper, .lower { min-height: 0; background: var(--page); }
  .views { display: flex; flex-direction: column; height: 100%; }
  .tabs { display: flex; flex-wrap: wrap; align-items: flex-end; padding: 6px 14px 0; border-bottom: 1px solid var(--edge); background: var(--chrome); }
  .unofficial { margin: 0 0 5px 20px; color: var(--soft); font-size: 12px; }
  .tabs [role=tablist] { display: flex; gap: 2px; }
  .tabs [role=tab] { margin-bottom: -1px; padding: 4px 16px; border: 1px solid transparent; color: var(--soft); }
  .tabs [role=tab][data-state=active] { border-color: var(--edge) var(--edge) var(--page); border-radius: 3px 3px 0 0; background: var(--page); color: var(--ink); }
  .scroll { flex: 1; min-height: 0; overflow: auto; }
  .pad { padding: 12px 16px; }
  .handle { height: 7px; border-block: 1px solid var(--edge); background: var(--chrome); cursor: row-resize; }
  .handle:is(:hover, [data-state=drag]) { background: var(--select); }

  .grid { width: 100%; border-collapse: separate; border-spacing: 0; white-space: nowrap; }
  .grid:focus-visible { outline-offset: -3px; }
  .grid thead th { position: sticky; top: 0; z-index: 1; padding: 5px 10px; border-bottom: 1px solid var(--edge); background: var(--page); color: var(--soft); font-weight: 400; text-align: right; }
  .grid thead button:not(.help):hover { color: var(--ink); text-decoration: underline; }
  .grid thead [aria-sort] { color: var(--ink); }
  .grid :is(th, td):is(.name, .to, .trail, .note) { text-align: left; }
  .grid td { height: 27px; padding: 0 10px; border-bottom: 1px solid var(--line); text-align: right; }
  .grid :is(th, td).tick { width: 26px; padding: 0 0 0 14px; color: var(--accent); font-weight: 700; }
  .grid .tick span:not(.placed, .sr) { visibility: hidden; }
  .grid .name { font-weight: 600; }
  .grid .name .key, .grid .name small { display: none; }
  .grid :is(.to, .units) { padding-left: 22px; }
  .grid .expected { font-weight: 600; }
  .grid thead :is(.name, .expected) { font-weight: 400; }
  .grid .note { width: 24%; padding-left: 22px; color: var(--soft); }
  .grid td.note { white-space: normal; line-height: 1.3; }
  .grid td.note.warn { color: var(--warn); }
  .grid .moved { margin-right: 5px; color: var(--soft); font-size: 9px; font-style: normal; }
  .grid .row { cursor: default; }
  .grid .row:hover { background: var(--hover); }
  .grid .row[aria-selected=true] { background: var(--select); }
  .grid .group th { padding: 12px 14px 5px; border-bottom: 1px solid var(--line); background: var(--page); color: var(--soft); font-weight: 400; text-align: left; }
  .grid .group button { margin-right: 12px; color: var(--ink); font-size: 14px; font-weight: 600; }
  .grid .group button span { color: var(--soft); font-weight: 400; }
  .grid .group i { display: inline-block; width: 16px; font-style: normal; }
  .empty { padding: 20px 14px; }

  .lower { overflow: auto !important; }
  .bar { position: sticky; top: 0; z-index: 2; display: flex; flex-wrap: wrap; gap: 4px 14px; align-items: center; padding: 8px 14px; border-bottom: 1px solid var(--line); background: var(--page); }
  h1 { font-size: 17px; line-height: 1.3; }
  .where { color: var(--soft); }
  .alert { padding: 2px 8px; border-radius: 3px; background: var(--warn-fill); color: var(--warn); }
  .acts { display: flex; gap: 6px; margin-left: auto; }
  .back { display: none; }
  .detail { display: grid; grid-template-columns: 356px minmax(320px, 1fr) 330px; }
  .detail > section { min-width: 0; padding: 12px 14px 16px; }
  .detail > section + section { border-left: 1px solid var(--line); }
  :is(h2, h3) { display: flex; align-items: center; font-size: 13px; font-weight: 600; }
  :is(h3, dl + dl) { margin-top: 6px; padding-top: 6px; border-top: 1px solid var(--line); }
  .order dl { display: grid; grid-template-columns: max-content minmax(0, 1fr); align-items: baseline; }
  .order :is(dt, dd) { display: flex; align-items: baseline; line-height: 23px; }
  .order dt { color: var(--soft); }
  .order dd { justify-content: flex-end; font-size: 14px; }
  .order .across { grid-column: 1 / -1; line-height: 1.45; }
  .order .across.quiet { font-size: 12px; text-align: right; }
  .order .entry .label { display: none; }
  .order .entry { padding-bottom: 2px; }
  /* The box sticks out by its own border and padding, so the number inside lines up with the ones below. */
  .order .entry .number-field { flex: none; }
  .order .entry .number-box { margin-right: -5px; line-height: 1.45; }
  .order .entry input { order: 1; width: 8em; font-weight: 600; }
  .order .entry .number-box button { border-right: 1px solid var(--line); border-left: 0; }
  .order .outof { margin-right: 10px; color: var(--soft); }
  .order .copy { min-width: 42px; margin-right: 10px; white-space: nowrap; color: var(--accent); font-size: 12px; text-align: right; text-decoration: underline; text-underline-offset: 2px; }
  .message { margin-bottom: 8px; padding: 7px 10px; border-radius: 3px; background: var(--note-fill); }
  .message.warn { background: var(--warn-fill); color: var(--warn); }
  .message :is(p, button) + :is(p, button) { margin-top: 6px; }
  .message .press { color: var(--ink); }
  .quiet { font-size: 12px; }
  p.quiet { margin-top: 6px; }
  .history header { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; }
  .toggle button { padding: 2px 10px; border: 1px solid var(--edge); margin-left: -1px; }
  .toggle button[data-state=on] { background: var(--select); }
  .trend .reading { grid-template-columns: 52px repeat(auto-fit, minmax(150px, 1fr)); gap: 0 12px; font-size: 13px; }
  .order-book table { font-size: 12px; }

  .status { display: flex; flex-wrap: wrap; border-top: 1px solid var(--edge); background: var(--chrome); }
  .status > span { display: flex; align-items: center; padding: 3px 14px; border-right: 1px solid var(--edge); }
  .status > span:not(.unsaved) { white-space: nowrap; }
  .status > span:last-child { border: 0; color: var(--soft); }
  .status b { font-weight: 600; }
  .status .link { margin-left: 12px; white-space: nowrap; }

  @media (max-width: 1320px) { .grid .cost { display: none; } }
  @media (max-width: 1180px) {
    .grid :is(.trail, .sell) { display: none; }
    .grid :is(thead th, td) { padding-inline: 7px; }
    .grid :is(.to, .units, .note) { padding-left: 14px; }
    .freshness { margin-left: 0; }
    .detail { grid-template-columns: 356px minmax(0, 1fr); }
    .rivals { grid-column: 1 / -1; border-top: 1px solid var(--line); border-left: 0 !important; }
  }
  @media (max-width: 900px) {
    height: auto; min-height: calc(100vh - var(--above, 0px)); font-size: 14px;
    .toolbar { gap: 8px 10px; padding-inline: 12px; }
    .number-field { flex: 1.5; }
    .number-field.few { flex: 1; }
    .toolbar .number-box { display: flex; }
    .toolbar .number-box input { flex: 1; width: 0 !important; }
    .toolbar .number-box .unit { font-size: 0; padding-right: 4px; }
    .toolbar .number-box .unit::before { content: "M"; font-size: 14px; }
    .approach, .filter, .freshness { width: 100%; }
    .tax { order: -1; width: 100%; }
    .tax select { height: 29px; margin-left: auto; }
    :is(.filter, .freshness) { display: flex; justify-content: space-between; align-items: center; }
    .modes { display: block; }
    .modes button { display: flex; justify-content: space-between; width: 100%; margin: -1px 0 0 !important; padding: 6px 10px; border-radius: 0 !important; }
    .panes, .upper { display: block !important; height: auto !important; overflow: visible !important; }
    .handle { display: none; }
    .grid { white-space: normal; }
    .grid :is(.units, .buy, .to, .margin, .note) { display: none; }
    .grid :is(thead th, th, td) { padding-inline: 5px; }
    .grid thead .help { display: grid; margin: 5px 0 5px auto; }
    .grid :is(th, td).tick { width: 20px; padding-left: 8px; }
    .grid td { height: 44px; }
    .grid td.name { position: relative; padding-left: 20px; line-height: 1.3; }
    .grid .name .key { position: absolute; left: 3px; top: calc(50% - 5px); display: block; }
    .grid .name small { display: block; color: var(--soft); font-size: 12px; font-weight: 400; }
    .grid .name small.warn { color: var(--warn); }
    .grid .group th { padding-inline: 8px; }
    .lower { display: none; overflow: visible !important; }
    .detail { display: block; }
    .detail > section + section { border-top: 1px solid var(--line); border-left: 0; }
    .trend .reading { grid-template-columns: 1fr 1fr; }
    .bar { position: static; }
    .bar h1 { flex-basis: 100%; font-size: 21px; }
    .back { display: block; }
    .acts { position: fixed; inset: auto 0 0; z-index: 3; margin: 0; padding: 8px 12px; border-top: 1px solid var(--edge); background: var(--chrome); }
    .acts .press { flex: 1 1 auto; padding: 9px 4px; text-align: center; white-space: nowrap; }
    .acts .main { flex: 1.8; }
    .order :is(dt, dd) { line-height: 32px; }
    .order dd { font-size: 16px; }
    .order .across { line-height: 1.45; }
    .order .quiet { font-size: 14px; }
    .status { position: sticky; bottom: 0; }
    .unofficial { order: -1; width: 100%; margin-left: 0; }
    .status .wide { display: none; }
    &.viewing :is(.toolbar, .upper, .status) { display: none !important; }
    &.viewing .lower { display: block; padding-bottom: 60px; }
  }
}
</style>
