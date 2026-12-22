<script setup lang="ts">
import { computed, ref } from "vue";
import { useWidth } from "../chart";
import { about, gain, percent, short, whole, type Flip } from "../planner";
import { pickedId, usePlanner } from "../usePlanner";

const props = withDefaults(defineProps<{ height?: number }>(), { height: 0 });
const { shown, current } = usePlanner();
const LEFT = 40, RIGHT = 14, TOP = 18, BOTTOM = 42, log = Math.log10;
const box = ref<HTMLElement | null>(null), width = useWidth(box), hovered = ref<string | null>(null);

const map = computed(() => {
  const W = width.value;
  if (W < 200) return null;
  const H = props.height || Math.max(400, Math.min(600, W * 0.7));
  const chosen = new Set(shown.value.chosen.map((flip) => flip.id));
  const all = [...shown.value.chosen, ...shown.value.rest.slice(0, W > 620 ? 45 : 20)].filter((flip) => flip.margin > 0.01);
  if (!all.length) return null;
  const costs = all.map((flip) => flip.cost), x0 = log(Math.min(...costs) * 0.8), x1 = log(Math.max(...costs) * 1.5), y0 = log(0.017), y1 = log(0.36);
  const x = (cost: number) => LEFT + ((log(cost) - x0) / (x1 - x0)) * (W - LEFT - RIGHT), y = (margin: number) => H - BOTTOM - ((log(margin) - y0) / (y1 - y0)) * (H - BOTTOM - TOP);
  const guides = [1e5, 3e5, 1e6, 3e6, 1e7, 3e7, 1e8].flatMap((profit) => {
    const from = Math.max(10 ** x0, profit / 10 ** y1), to = Math.min(10 ** x1, profit / 10 ** y0);
    return from < to ? [{ x1: x(from), y1: y(profit / from), x2: x(to), y2: y(profit / to), label: x(to) > LEFT + 110 ? `${short(profit).replace(".0", "")} if it all sells` : "" }] : [];
  });
  const marks = all.map((flip) => ({ flip, x: x(flip.cost), y: y(flip.margin), inPlan: chosen.has(flip.id) }));
  const taken: number[][] = [];
  const isPicked = (flip: Flip) => flip.id === current.value?.id;
  const labels = marks.filter((mark) => mark.inPlan || isPicked(mark.flip)).sort((a, b) => Number(isPicked(b.flip)) - Number(isPicked(a.flip)) || (b.flip.expected ?? 0) - (a.flip.expected ?? 0)).flatMap((mark) => {
    const half = mark.flip.name.length * 3.5, at = Math.min(Math.max(mark.x, LEFT + half), W - half);
    const area = (base: number) => [at - half, base - 12, at + half, base + 3] as const;
    const free = (base: number) => {
      const [l, t, r, b] = area(base);
      return !taken.some(([l2, t2, r2, b2]) => l < r2! + 4 && r > l2! - 4 && t < b2! && b > t2!) && !marks.some((other) => other !== mark && other.x > l - 6 && other.x < r + 6 && other.y > t - 6 && other.y < b + 6);
    };
    const base = [mark.y - 12, mark.y + 22].find(free) ?? (isPicked(mark.flip) ? mark.y - 12 : null);
    if (base === null) return [];
    taken.push([...area(base)]);
    return [{ x: at, y: base, text: mark.flip.name }];
  });
  return {
    W, H, guides, labels, marks: [...marks].reverse(),
    rows: [0.02, 0.05, 0.1, 0.2, 0.3].map((margin) => ({ at: y(margin), label: `${Math.round(margin * 100)}%` })),
    columns: [1e4, 1e5, 1e6, 1e7, 1e8, 1e9].filter((cost) => log(cost) >= x0 && log(cost) <= x1).map((cost) => ({ at: x(cost), label: short(cost).replace(/\.0+/, "") })),
  };
});
const tip = computed(() => map.value?.marks.find((mark) => mark.flip.id === hovered.value));
</script>

<template>
  <div class="map">
    <p class="quiet">Higher is a better margin. Further right ties up more coins. Dashed lines join flips that make the same profit if everything fills and sells, which is less likely for some items than others. Filled marks are in your plan.</p>
    <p class="map-key"><span><i class="key npc" />Sell to an NPC</span><span><i class="key offer" />List a sell offer</span></p>
    <div ref="box" class="map-box">
      <svg v-if="map" :viewBox="`0 0 ${map.W} ${map.H}`" :width="map.W" :height="map.H" role="group" aria-label="Flips by coins needed and margin">
        <g v-for="row in map.rows" :key="row.label"><line class="rule" :x1="LEFT" :x2="map.W - RIGHT" :y1="row.at" :y2="row.at" /><text :x="LEFT - 7" :y="row.at + 4" text-anchor="end">{{ row.label }}</text></g>
        <text v-for="column in map.columns" :key="column.label" :x="column.at" :y="map.H - BOTTOM + 18" text-anchor="middle">{{ column.label }}</text>
        <text x="0" y="8">Margin</text><text :x="map.W - RIGHT" :y="map.H - 4" text-anchor="end">Coins the order needs</text>
        <g v-for="guide in map.guides" :key="guide.x1 + guide.y1"><line class="guide" :x1="guide.x1" :y1="guide.y1" :x2="guide.x2" :y2="guide.y2" /><text class="halo" :x="guide.x2 - 6" :y="guide.y2 - 6" text-anchor="end">{{ guide.label }}</text></g>
        <g v-for="mark in map.marks" :key="mark.flip.id" class="mark" :class="{ out: !mark.inPlan, on: mark.flip.id === current?.id }" :style="{ '--tone': `var(--${mark.flip.exit})` }" tabindex="0" role="button" :aria-pressed="mark.flip.id === current?.id"
          :aria-label="`${mark.flip.name}, ${percent(mark.flip.margin)} margin, ${gain(mark.flip.expected)} expected profit, ${mark.inPlan ? 'in your plan' : mark.flip.why}`"
          @click="pickedId = mark.flip.id" @keydown.enter="pickedId = mark.flip.id" @keydown.space.prevent="pickedId = mark.flip.id" @pointerenter="hovered = mark.flip.id" @pointerleave="hovered = null" @focus="hovered = mark.flip.id" @blur="hovered = null">
          <circle :cx="mark.x" :cy="mark.y" r="13" class="target" />
          <circle v-if="mark.flip.exit === 'npc'" class="shape" :cx="mark.x" :cy="mark.y" r="7" /><rect v-else class="shape" :x="mark.x - 6" :y="mark.y - 6" width="12" height="12" />
        </g>
        <text v-for="label in map.labels" :key="label.text" class="strong halo" :x="label.x" :y="label.y" text-anchor="middle">{{ label.text }}</text>
      </svg>
      <div v-if="tip && map" class="map-tip" :style="{ left: `${Math.max(0, Math.min(map.W - 210, tip.x - 105))}px`, top: `${tip.y + 16}px` }">
        <b>{{ tip.flip.name }}</b><br />{{ percent(tip.flip.margin) }} margin on {{ short(tip.flip.cost) }}<br />{{ gain(tip.flip.expected) }} expected profit<br />Likely to get {{ about(tip.flip.likely) }} of {{ whole(tip.flip.units) }}<br />{{ tip.flip.why }}
      </div>
    </div>
  </div>
</template>

<style>
.map-box { position: relative; margin-top: 8px; }
.map svg { display: block; overflow: visible; }
.map-key { display: flex; gap: 18px; font-size: .875rem; }
.map .guide { stroke: var(--soft); stroke-dasharray: 3 5; opacity: .7; }
.map .halo { paint-order: stroke; stroke: var(--page); stroke-width: 4px; stroke-linejoin: round; }
.map .mark { cursor: pointer; outline: none; }
.map .target { fill: transparent; }
.map .shape { fill: var(--tone); stroke: var(--page); stroke-width: 2; }
.map .out .shape { fill: var(--page); stroke: var(--tone); }
.map .mark:is(.on, :hover, :focus-visible) .shape { stroke: var(--ink); stroke-width: 3; }
.map-tip { position: absolute; z-index: 2; width: 210px; padding: 7px 9px; background: var(--ink); color: var(--page); font-size: .8125rem; pointer-events: none; }
</style>
