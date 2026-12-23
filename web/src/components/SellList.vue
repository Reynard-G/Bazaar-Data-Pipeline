<script setup lang="ts">
import { computed } from "vue";
import { about, clock, gain, price, whole, WAYS, type Holding } from "../planner";
import { usePlanner } from "../usePlanner";
import HelpTip from "./HelpTip.vue";

const { ready, listed, tripSales, made, holding, holdings, routeOf, isUndercut, hasPrice, lowest, undoSale, profitOf, pick } = usePlanner();
const groups = computed(() =>
  [{ title: "Ready to sell", text: "List these, or sell them outright", items: ready.value }, { title: "Listed", text: "Waiting for buyers", items: listed.value }].filter((group) => group.items.length),
);
function note(item: Holding): { text: string; warn?: boolean } {
  const route = routeOf(item);
  if (isUndercut(item)) return { text: `Undercut, lowest offer is ${price(lowest(item)!)}`, warn: true };
  if (!hasPrice(item.order.id) && item.way !== "npc") return { text: "No current price", warn: true };
  if (!route) return { text: "Nobody else is selling", warn: true };
  if (route.profit < 0) return { text: "Sells for less than you paid", warn: true };
  if (item.listedAt !== null) return { text: `Listed ${clock(item.listedAt)}` };
  if (route.expected === null) return { text: "Other offers are cheaper" };
  return { text: item.way === "offer" ? `About ${about(item.units * route.sold)} of ${whole(item.units)} likely to sell` : "Sells at once" };
}
</script>

<template>
  <table v-if="holdings.size || tripSales.length" class="grid sell-list" aria-label="Items to sell">
    <thead><tr>
      <th class="tick"><span class="sr">Listed</span></th>
      <th scope="col" class="name">Item</th><th scope="col" class="units">Units</th><th scope="col" class="paid">You paid</th><th scope="col" class="to">Sell to</th><th scope="col" class="at">Sell at</th>
      <th scope="col" class="expected">Expected profit<HelpTip topic="saleProfit" /></th><th scope="col" class="note">Note</th>
    </tr></thead>
    <tbody v-for="group in groups" :key="group.title">
      <tr class="group"><th colspan="8" scope="rowgroup"><b>{{ group.title }} <span>{{ group.items.length }}</span></b> <span>{{ group.text }}</span></th></tr>
      <tr v-for="item in group.items" :key="item.key" class="row" :aria-selected="item.key === holding?.key" @click="pick(item.key)">
        <td class="tick"><span :class="{ placed: item.listedAt !== null }">✓</span></td>
        <td class="name"><i class="key" :class="item.way" /><button type="button">{{ item.order.name }}</button><small :class="{ warn: note(item).warn }">{{ note(item).text }}</small></td>
        <td class="units">{{ whole(item.units) }}</td><td class="paid">{{ price(item.order.buy) }}</td>
        <td class="to"><i class="key" :class="item.way" />{{ WAYS[item.way] }}</td><td class="at">{{ routeOf(item) ? price(routeOf(item)!.price) : "unknown" }}</td>
        <td class="expected">{{ gain(routeOf(item)?.expected ?? null) }}</td>
        <td class="note" :class="{ warn: note(item).warn }">{{ note(item).text }}</td>
      </tr>
    </tbody>
    <tbody v-if="tripSales.length">
      <tr class="group"><th colspan="8" scope="rowgroup"><b>Sold <span>{{ tripSales.length }}</span></b> <span>You made {{ gain(made) }} after tax<HelpTip topic="made" /></span></th></tr>
      <tr v-for="(sale, index) in tripSales" :key="`${sale.holding.key} ${tripSales.length - index}`" class="done">
        <td class="tick" /><td class="name"><i class="key" :class="sale.way" />{{ sale.holding.order.name }}<small><button type="button" class="link" :aria-label="`Undo selling ${sale.holding.order.name}`" @click="undoSale(sale)">Undo</button></small></td>
        <td class="units">{{ whole(sale.units) }}</td><td class="paid">{{ price(sale.holding.order.buy) }}</td>
        <td class="to"><i class="key" :class="sale.way" />{{ WAYS[sale.way] }}</td><td class="at">{{ price(sale.price) }}</td>
        <td class="expected">{{ gain(profitOf(sale)) }}</td><td class="note"><button type="button" class="link" :aria-label="`Undo selling ${sale.holding.order.name}`" @click="undoSale(sale)">Undo</button></td>
      </tr>
    </tbody>
  </table>
  <p v-else class="empty">Nothing to sell yet. When a buy order fills, open it in the Buy list and press Collected. It moves here.</p>
</template>

<style>
.desk .sell-list {
  .group b { display: inline-block; margin-right: 12px; color: var(--ink); font-size: 14px; font-weight: 600; }
  .group b span { color: var(--soft); font-weight: 400; }
  .group .help { margin: 0 0 0 5px; color: var(--soft); font-size: 10px; font-weight: 700; }
  .group .help:is(:hover, [aria-expanded=true]) { color: var(--on-accent); }
  .row .name button { font-weight: inherit; }
  .done .name { font-weight: 400; }
  .key.now { background: var(--soft); }
}
@media (max-width: 900px) { .desk .sell-list :is(.paid, .at) { display: none; } }
</style>
