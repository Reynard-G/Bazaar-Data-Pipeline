<script setup lang="ts">
import { computed } from "vue";
import { wholePercent } from "../planner";

const props = defineProps<{ chances: { nothing: number; everything: number } }>();
const parts = computed(() => {
  const none = Math.round(100 * props.chances.nothing), all = Math.round(100 * props.chances.everything);
  // "Some" is what's left, so the three always add up to 100.
  return [{ key: "none", label: "nothing", share: none }, { key: "some", label: "some", share: 100 - none - all }, { key: "all", label: "all", share: all }];
});
</script>

<template>
  <div class="fill-chances">
    <div class="fill-bar" aria-hidden="true"><i v-for="chance in parts" :key="chance.key" :class="chance.key" :style="{ flexGrow: chance.share }" /></div>
    <ul aria-label="Chance of getting"><li v-for="chance in parts" :key="chance.key"><i :class="chance.key" aria-hidden="true" />{{ wholePercent(chance.share / 100) }} {{ chance.label }}</li></ul>
  </div>
</template>

<style>
.fill-chances { width: 100%; font-size: .8125rem; }
.fill-chances ul { display: flex; justify-content: space-between; margin-top: 3px; }
.fill-bar { display: flex; gap: 2px; height: 10px; margin-top: 3px; }
.fill-bar i { flex: 0 1 0; }
.fill-chances li i { display: inline-block; width: 9px; height: 9px; margin-right: 5px; }
.fill-chances .none { border: 1px solid var(--soft); }
.fill-chances .some { background: color-mix(in srgb, var(--accent) 50%, var(--page)); }
.fill-chances .all { background: var(--accent); }
</style>
