<script setup lang="ts">
import { RadioGroupItem, RadioGroupRoot } from "reka-ui";
import { computed, ref, watch } from "vue";
import { about, clock, gain, price, short, whole, wholePercent, WAYS, type Way } from "../planner";
import { pickedKey, trip, usePlanner } from "../usePlanner";
import CopyValue from "./CopyValue.vue";
import FillChances from "./FillChances.vue";
import HelpTip from "./HelpTip.vue";
import NumberBox from "./NumberBox.vue";
import OrderBook from "./OrderBook.vue";
import RangeToggle from "./RangeToggle.vue";
import TrendChart from "./TrendChart.vue";

const { holding: held, toSell, routes, lowest, nextOffer, isUndercut, hasPrice, pricesAreOld, age, npcReset, stepToSell, chooseWay, askPrice, list, unlist, sell, canUndoCollected, undoCollected } = usePlanner();
const holding = computed(() => held.value!);
const order = computed(() => holding.value.order);
const route = computed(() => routes.value.find((other) => other.way === holding.value.way));
const ways = computed(() => (Object.keys(WAYS) as Way[]).map((way) => ({ way, route: routes.value.find((other) => other.way === way) })).filter(({ way, route }) => way === "offer" || route));
const position = computed(() => toSell.value.findIndex((other) => other.key === holding.value.key));
const isListed = computed(() => holding.value.listedAt !== null);
const isPriced = computed(() => hasPrice(order.value.id));
const canSell = computed(() => isListed.value || holding.value.way !== "offer");
const losesEveryWay = computed(() => routes.value.length > 0 && routes.value.every((other) => (other.expected ?? other.profit) < 0));
const next = computed(() => nextOffer(holding.value));

const sold = ref(0);
watch(() => [holding.value.key, holding.value.units, holding.value.way, route.value?.units], () => (sold.value = route.value?.units ?? 0), { immediate: true });
</script>

<template>
  <header class="bar">
    <button type="button" class="link back" @click="pickedKey = null">Back to list</button>
    <h1>{{ order.name }}</h1>
    <span class="where">{{ position + 1 }} of {{ toSell.length }} to sell</span>
    <p class="acts">
      <template v-if="toSell.length > 1"><button type="button" class="press" :disabled="!position" @click="stepToSell(-1)">Previous</button><button type="button" class="press" :disabled="position === toSell.length - 1" @click="stepToSell(1)">Next</button></template>
      <button v-if="isListed" type="button" class="press" @click="unlist(holding.key)">Undo listed</button>
      <button v-else-if="canUndoCollected(holding)" type="button" class="press" @click="undoCollected(holding.key)">Undo collected</button>
      <button v-if="canSell" type="button" class="press main" :disabled="!sold" @click="sell(holding.key, sold)">Sold {{ whole(sold) }}</button>
      <button v-else type="button" class="press main" :disabled="!route" @click="list(holding.key, route!.price)">I listed this</button>
    </p>
  </header>
  <div class="detail">
    <section class="order">
      <div v-if="isListed" class="message" :class="{ warn: isUndercut(holding) || !isPriced }">
        <p><b>Listed at {{ price(holding.asking!) }}</b>, {{ clock(holding.listedAt!) }}. When you claim the coins, enter how many sold and press Sold.</p>
        <p v-if="!isPriced">This item has no current price here, so check in game whether you’ve been undercut.</p>
        <template v-if="isUndercut(holding)">
          <p>You’ve been undercut. The lowest offer is now {{ price(lowest(holding)!) }}, so yours waits behind it.</p>
          <button type="button" class="press" @click="list(holding.key, next!)">I moved it to {{ price(next!) }}</button>
        </template>
      </div>
      <p v-else-if="!isPriced && holding.way !== 'npc'" class="message warn"><b>This item has no current price here.</b> Check the lowest sell offer in game and enter your own price.</p>
      <p v-else-if="holding.way === 'offer' && !route" class="message warn"><b>Nobody else is selling this,</b> so there’s no offer to price against. Enter your own price.</p>
      <p v-else-if="losesEveryWay" class="message warn"><b>Selling now would lose money.</b> You can wait instead, but the page can’t tell whether the price will recover.</p>
      <p v-else-if="pricesAreOld && holding.asking === null && holding.way !== 'npc'" class="message warn"><b>This price is {{ age.replace(" ago", "") }} old.</b> Check {{ holding.way === "offer" ? "the lowest sell offer in game and enter the price you’ll use" : "the top buy orders in game before you sell" }}.</p>

      <template v-if="!isListed">
        <h3 id="ways-label">Sell to, and expected profit<HelpTip topic="ways" /></h3>
        <RadioGroupRoot :model-value="holding.way" class="ways" aria-labelledby="ways-label" @update:model-value="chooseWay(holding.key, $event as Way)">
          <RadioGroupItem v-for="option in ways" :key="option.way" :value="option.way"><span><i class="key" :class="option.way" />{{ WAYS[option.way] }}</span> <b>{{ option.route?.expected == null ? "No estimate" : gain(option.route.expected) }}</b></RadioGroupItem>
        </RadioGroupRoot>
      </template>
      <dl>
        <template v-if="holding.way === 'offer' && !isListed">
          <dt>Your price<HelpTip topic="offerPrice" /></dt>
          <dd class="entry"><CopyValue v-if="route" :value="route.price" label="price" /><NumberBox :key="holding.key" :model-value="route?.price ?? order.sell" label="Your price" :min="0.1" :max="1e10" :step="0.1" :decimals="1" @update:model-value="askPrice(holding.key, $event)" /></dd>
        </template>
        <template v-else-if="route && !isListed"><dt>{{ holding.way === "now" ? "Average price" : "Sell at" }}</dt><dd>{{ price(route.price) }}</dd></template>
        <template v-if="!canSell"><dt>Units</dt><dd><CopyValue :value="holding.units" label="units" />{{ whole(holding.units) }}</dd></template>
        <template v-else><dt>Units sold</dt><dd class="entry"><span class="outof">of {{ whole(holding.units) }}</span><NumberBox :key="`${holding.key} ${holding.way}`" v-model="sold" label="Units sold" :min="0" :max="route?.units ?? 0" /></dd></template>
        <dd v-if="route && route.units < holding.units" class="across quiet">{{ holding.way === "npc" ? `Today’s NPC limit has room for ${whole(route.units)}. It starts over at ${clock(npcReset)}.` : `The listed buy orders take only ${whole(route.units)}.` }}</dd>
        <dd v-else-if="canSell && sold < holding.units" class="across quiet">The other {{ whole(holding.units - sold) }} {{ isListed ? "stay listed" : "stay here to sell" }}.</dd>
      </dl>
      <dl v-if="route && holding.way === 'offer'">
        <dt>Likely to sell<HelpTip topic="likelyOffer" /></dt>
        <template v-if="route.expected !== null"><dd>about {{ about(holding.units * route.sold) }} ({{ wholePercent(route.sold) }})</dd><dd class="across"><FillChances :chances="route" /></dd><dd class="across quiet">within {{ trip.hours }} {{ trip.hours === 1 ? "hour" : "hours" }} of listing it</dd></template>
        <template v-else><dd>No estimate</dd><dd class="across quiet">Estimates are for offers that start as the lowest. A higher one waits behind others and usually sells less.</dd></template>
      </dl>
      <dl v-if="route">
        <dt>You paid</dt><dd>{{ price(order.buy) }}</dd>
        <dt>You get after tax</dt><dd>{{ short(route.units * route.each) }}</dd>
        <dt>Profit{{ holding.way === "offer" ? " if it all sells" : "" }}</dt><dd><b>{{ gain(route.profit) }}</b></dd>
      </dl>
    </section>
    <section v-if="isPriced" class="history"><header><h2>Is this price normal?<HelpTip topic="normalPrice" /></h2><RangeToggle /></header><TrendChart :flip="order" selling :price-height="190" /></section>
    <section v-if="isPriced" class="rivals"><h2>Competing orders<HelpTip topic="book" /></h2><OrderBook :id="order.id" :selling="holding.way === 'offer' && route ? [route.price, holding.units] : null" /></section>
  </div>
</template>

<style>
.desk .order > h3:first-child { margin-top: 0; padding-top: 0; border-top: 0; }
.desk .ways {
  margin: 5px 0 6px;
  button { display: flex; justify-content: space-between; width: 100%; margin-top: -1px; padding: 5px 10px; border: 1px solid var(--edge); background: var(--control); }
  button:hover { background: var(--hover); }
  button[data-state=checked] { position: relative; border-color: var(--accent); background: var(--select); }
  b { font-weight: 600; }
  .key.now { background: var(--soft); }
}
@media (max-width: 900px) { .desk .ways button { padding-block: 10px; } }
</style>
