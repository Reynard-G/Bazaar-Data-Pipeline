<script setup lang="ts">
import { computed } from "vue";
import { dailyMargins, quantile, type Flip } from "../planner";
import { market } from "../usePlanner";

const props = defineProps<{ flip: Flip }>();
const path = computed(() => {
  const { id, exit, sell, margin } = props.flip;
  const values = dailyMargins(market.value, id, exit, sell).slice(-30);
  const top = Math.max(margin, quantile(values.filter((value) => value !== null).map(Math.abs), 0.9)) * 1.1;
  return values.map((value, day) => (value === null ? "" : `M${day * 3 + 1} 15V${(15 - Math.max(-5, Math.min(15, (15 * value) / top))).toFixed(1)}`)).join("");
});
</script>

<template>
  <svg class="spark" viewBox="0 0 90 20" width="90" height="20" aria-hidden="true">
    <line class="rule" x2="90" y1="15" y2="15" /><path :d="path" :stroke="`var(--${flip.exit})`" stroke-width="2" />
  </svg>
</template>
