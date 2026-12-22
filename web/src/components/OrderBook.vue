<script setup lang="ts">
import { computed } from "vue";
import { price, whole, type Flip, type Level } from "../planner";
import { market } from "../usePlanner";

const props = withDefaults(defineProps<{ flip: Flip; rows?: number }>(), { rows: 8 });
const book = computed(() => market.value.book[props.flip.id] ?? [[], []]);
const total = (levels: Level[]) => levels.reduce((units, level) => units + level[1], 0);
const near = (levels: Level[]) => {
  const inside = levels.filter(([at]) => Math.abs(at / levels[0]![0] - 1) <= 0.01);
  // The API lists 30 levels a side, so a full list may hide more.
  return (inside.length === 30 ? "at least " : "") + whole(total(inside));
};
const ahead = computed(() => book.value[0].filter(([at]) => at > props.flip.buy));

interface Line { level: Level; own: boolean }
/** One side of the book with the player's order in its place in line, or last when it is further back than the rows shown. */
function lineUp(levels: Level[], own: Level | null, isAhead: (at: number, mine: number) => boolean): Line[] {
  const lines = levels.map((level) => ({ level, own: false }));
  if (!own) return lines.slice(0, props.rows);
  const mine = { level: own, own: true }, place = levels.filter(([at]) => isAhead(at, own[0])).length;
  return place < props.rows ? [...lines.slice(0, place), mine, ...lines.slice(place)].slice(0, props.rows) : [...lines.slice(0, props.rows - 1), mine];
}
const buys = computed(() => lineUp(book.value[0], [props.flip.buy, props.flip.units], (at, mine) => at > mine));
const sells = computed(() => lineUp(book.value[1], props.flip.exit === "offer" ? [props.flip.sell, props.flip.units] : null, (at, mine) => at < mine));
const most = computed(() => Math.max(1, ...[...buys.value, ...sells.value].map((line) => line.level[1])));
const width = (line?: Line) => ({ width: `${(100 * (line?.level[1] ?? 0)) / most.value}%` });
</script>

<template>
  <div class="order-book">
    <p>{{ ahead.length ? `${whole(total(ahead))} units are ahead of your buy order.` : "Your price puts you first in line." }}
      Within 1% of the top price, other buy orders want {{ near(book[0]) }} units<template v-if="flip.exit === 'offer'"> and other sell offers have {{ near(book[1]) }}</template>. Yours is highlighted.</p>
    <table>
      <thead><tr><th scope="col">Units</th><th scope="col">Buying at</th><th scope="col">Selling at</th><th scope="col">Units</th></tr></thead>
      <tbody>
        <tr v-for="row in Math.max(buys.length, sells.length)" :key="row">
          <td :class="{ own: buys[row - 1]?.own }"><i class="depth buys" :style="width(buys[row - 1])" /><span v-if="buys[row - 1]?.own" class="sr">Your order, </span>{{ buys[row - 1] ? whole(buys[row - 1]!.level[1]) : "" }}</td>
          <td :class="{ own: buys[row - 1]?.own }">{{ buys[row - 1] ? price(buys[row - 1]!.level[0]) : "" }}</td>
          <td :class="{ own: sells[row - 1]?.own }">{{ sells[row - 1] ? price(sells[row - 1]!.level[0]) : "" }}</td>
          <td :class="{ own: sells[row - 1]?.own }"><i class="depth sells" :style="width(sells[row - 1])" /><span v-if="sells[row - 1]?.own" class="sr">Your offer, </span>{{ sells[row - 1] ? whole(sells[row - 1]!.level[1]) : "" }}</td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style>
.order-book table { width: 100%; margin-top: 8px; border-collapse: collapse; table-layout: fixed; font-size: .8125rem; }
.order-book :is(th, td) { position: relative; padding: 3px 6px; text-align: right; white-space: nowrap; }
.order-book th { color: var(--soft); font-weight: 400; }
.order-book .own { background: var(--select); }
.order-book .depth { position: absolute; inset: 2px 0; opacity: .24; pointer-events: none; }
.order-book .buys { left: auto; background: var(--ink); }
.order-book .sells { right: auto; background: var(--offer); }
</style>
