<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ticks, useWidth } from "../chart";
import { days, isUnusuallyHigh, lowestOffer, monthDay, percent, price, quantile, usualMargin, type Day, type Flip } from "../planner";
import { market, range } from "../usePlanner";

// Prices sit above daily margins on one time axis, so a single crosshair reads both.
const props = withDefaults(defineProps<{ flip: Flip; /** Judge the sell price instead of the margin. */ selling?: boolean; priceHeight?: number; marginHeight?: number }>(), { priceHeight: 170, marginHeight: 80 });
const GUTTER = 48, GAP = 44, DAY = 864e5;
const box = ref<HTMLElement | null>(null), width = useWidth(box), cursor = ref<number | null>(null);
watch(() => [props.flip.id, range.value], () => (cursor.value = null));

const npc = computed(() => props.flip.exits.find((sale) => sale.exit === "npc")?.sell);
const points = computed(() => days(market.value, props.flip, range.value));
const reading = computed(() => points.value[cursor.value ?? points.value.length - 1]!);
const verdict = computed(() => {
  if (props.selling) {
    const now = lowestOffer(market.value, props.flip.id), asks = (market.value.asks[props.flip.id] ?? []).slice(-30).filter((ask) => ask !== null), usual = quantile(asks, 0.5);
    if (!now || !usual) return "There’s too little price history to say.";
    const change = now / usual - 1, typical = `a typical day last month (${price(usual)})`;
    return Math.abs(change) < 0.03 ? `Yes. The lowest sell offer is close to ${typical}.` : `The lowest sell offer is ${percent(Math.abs(change))} ${change > 0 ? "above" : "below"} ${typical}.`;
  }
  const { id, exit, sell, margin } = props.flip;
  const usual = usualMargin(market.value, id, exit, sell), now = percent(margin);
  if (usual <= 0) return `No. It’s ${now} now, but on a typical day last month this flip lost money.`;
  if (isUnusuallyHigh(margin, usual)) return `It’s higher than usual: ${now} now against ${percent(usual)} on a typical day last month. It may not last.`;
  if (margin < usual * 0.67) return `It’s lower than usual: ${now} now against ${percent(usual)} on a typical day last month.`;
  return `Yes. It’s ${now} now, and ${percent(usual)} on a typical day last month.`;
});

const chart = computed(() => {
  const list = points.value, W = width.value, P = props.priceHeight, M = props.selling ? 0 : props.marginHeight, below = props.selling ? 0 : GAP, H = P + below + M + 22;
  if (W < 120) return null;
  const from = market.value.taken - range.value * DAY;
  const x = (time: number) => GUTTER + ((time - from) / (market.value.taken - from)) * (W - GUTTER - 6);
  const prices = [...list.flatMap((day) => (day.ask ? [day.buy, day.ask] : [day.buy])), ...(props.selling ? [props.flip.buy] : [])];
  const most = Math.max(...prices, npc.value ?? 0), high = Math.min(most, quantile(prices, 0.95) * 1.15) * 1.02, low = Math.min(...prices, npc.value ?? Infinity) * 0.98;
  const y = (value: number) => 8 + (1 - (Math.min(value, high) - low) / (high - low)) * (P - 8);
  const margins = list.map((day) => day.margin).filter((value) => value !== null), widest = Math.max(...margins);
  const top = Math.max(0.01, Math.min(widest, Math.max(props.flip.margin, quantile(margins, 0.95) * 1.25))) * 1.05;
  const bottom = Math.max(Math.min(0, ...margins), -top) * 1.05;
  const z = (value: number) => P + GAP + (1 - (Math.max(bottom, Math.min(value, top)) - bottom) / (top - bottom)) * M;
  const line = (key: "buy" | "ask") => {
    let solid = "", dotted = "", last: Day | undefined;
    for (const day of list) {
      const value = day[key];
      if (value === null) { last = undefined; continue; }
      const here = `${x(day.time).toFixed(1)} ${y(value).toFixed(1)}`;
      if (last && day.time - last.time < 1.6 * DAY) solid += `L${here}`;
      else {
        if (last) dotted += `M${x(last.time).toFixed(1)} ${y(last[key]!).toFixed(1)}L${here}`;
        solid += `M${here}`;
      }
      last = day;
    }
    return { solid, dotted };
  };
  const exitAt = (day: Day) => (props.flip.exit === "npc" ? npc.value : day.ask), whole = list.filter(exitAt);
  const bar = Math.max(2, Math.min(14, (W - GUTTER) / range.value - 2)), step = range.value === 14 ? 3 : range.value === 30 ? 7 : 21;
  return {
    W, H, P, x, y, npcY: npc.value && y(npc.value), end: P + below + M, paidY: props.selling ? y(props.flip.buy) : null,
    clipped: most > high * 1.001 || (!props.selling && widest > top),
    lines: [{ color: "var(--offer)", ...line("ask") }, { color: "var(--ink)", ...line("buy") }],
    gap: [...whole.map((day) => `${x(day.time)},${y(exitAt(day)!)}`), ...[...whole].reverse().map((day) => `${x(day.time)},${y(day.buy)}`)].join(" "),
    prices: ticks(low, high, P < 150 ? 3 : 4).map(([value, label]) => ({ at: y(value), label })),
    margins: props.selling ? [] : ticks(bottom * 100, top * 100, 3).map(([value, label]) => ({ at: z(value / 100), label: `${label}%` })),
    bars: props.selling ? [] : list.flatMap((day) => day.margin === null ? [] : [{ x: x(day.time) - (day.now ? bar : bar / 2), y: Math.min(z(0), z(day.margin)), width: bar, height: Math.max(1, Math.abs(z(day.margin) - z(0))), now: day.now }]),
    dates: Array.from({ length: Math.floor(range.value / step) }, (_, index) => market.value.taken - (index + 1) * step * DAY).filter((time) => x(time) > GUTTER + 14).map((time) => ({ at: x(time), label: monthDay(time) })),
  };
});
function follow(event: PointerEvent) {
  const shape = chart.value;
  if (!shape) return;
  const at = event.clientX - (event.currentTarget as Element).getBoundingClientRect().left;
  cursor.value = points.value.reduce((nearest, day, index) => (Math.abs(shape.x(day.time) - at) < Math.abs(shape.x(points.value[nearest]!.time) - at) ? index : nearest), 0);
}
const move = (by: number) => (cursor.value = Math.max(0, Math.min(points.value.length - 1, (cursor.value ?? points.value.length - 1) + by)));
</script>

<template>
  <div class="trend">
    <p class="verdict"><slot /> {{ verdict }}</p>
    <div class="reading">
      <b>{{ reading.now ? "Now" : monthDay(reading.time) }}</b>
      <span><i class="key offer" />Sell offers {{ reading.ask ? price(reading.ask) : "none" }}</span>
      <span><i class="key order" />Buy orders {{ price(reading.buy) }}</span>
      <span v-if="npc"><i class="key npc" />NPC {{ price(npc) }}</span>
      <span v-if="selling"><i class="key paid" />You paid {{ price(flip.buy) }}</span>
      <span v-else>Margin {{ reading.margin === null ? "unknown" : percent(reading.margin) }}</span>
    </div>
    <div ref="box">
      <svg v-if="chart" :viewBox="`0 0 ${chart.W} ${chart.H}`" :width="chart.W" :height="chart.H" tabindex="0" role="img" :aria-label="`${selling ? 'Prices' : 'Prices and daily margin'} for ${flip.name}. Use the arrow keys to read each day.`"
        @pointermove="follow" @pointerleave="cursor = null" @blur="cursor = null" @keydown.left.prevent="move(-1)" @keydown.right.prevent="move(1)">
        <g v-for="tick in [...chart.prices, ...chart.margins]" :key="`${tick.at}${tick.label}`"><line class="rule" :x1="GUTTER" :x2="chart.W" :y1="tick.at" :y2="tick.at" /><text :x="GUTTER - 7" :y="tick.at + 4" text-anchor="end">{{ tick.label }}</text></g>
        <polygon :points="chart.gap" :fill="`var(--${flip.exit})`" opacity=".12" />
        <line v-if="chart.npcY" :x1="GUTTER" :x2="chart.W" :y1="chart.npcY" :y2="chart.npcY" stroke="var(--npc)" stroke-width="2" />
        <line v-if="chart.paidY !== null" :x1="GUTTER" :x2="chart.W" :y1="chart.paidY" :y2="chart.paidY" stroke="var(--accent)" stroke-width="2" stroke-dasharray="7 5" />
        <template v-for="line in chart.lines" :key="line.color">
          <path :d="line.solid" fill="none" :stroke="line.color" stroke-width="2" stroke-linejoin="round" /><path :d="line.dotted" fill="none" :stroke="line.color" stroke-width="2" stroke-dasharray="2 5" />
        </template>
        <text v-if="!selling" class="strong" x="0" :y="chart.P + GAP - 16">Margin each day</text>
        <rect v-for="bar in chart.bars" :key="bar.x" :x="bar.x" :y="bar.y" :width="bar.width" :height="bar.height" :fill="`var(--${flip.exit})`" :opacity="bar.now ? 1 : .5" />
        <text v-for="date in chart.dates" :key="date.at" :x="date.at" :y="chart.H - 3" text-anchor="middle">{{ date.label }}</text>
        <text :x="chart.W" :y="chart.H - 3" text-anchor="end">Now</text>
        <line v-if="cursor !== null" class="cursor" :x1="chart.x(reading.time)" :x2="chart.x(reading.time)" y1="4" :y2="chart.end" />
      </svg>
    </div>
    <p v-if="chart?.clipped" class="quiet">Spikes are cut off to keep the rest readable. Point at a day for its real value.</p>
  </div>
</template>

<style>
.trend svg { display: block; overflow: visible; touch-action: pan-y; }
.trend .reading { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 0 16px; margin: 6px 0 4px; font-size: .875rem; }
.trend .key.paid { width: 12px; height: 0; border-top: 2px dashed var(--accent); background: none; vertical-align: middle; }
.trend .cursor { stroke: var(--soft); }
</style>
