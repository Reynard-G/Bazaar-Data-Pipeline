<script setup lang="ts">
import { ToggleGroupItem, ToggleGroupRoot } from "reka-ui";
import { range } from "../usePlanner";

const choices = [[14, "2 weeks"], [30, "30 days"], [94, "3 months"]] as const;
</script>

<template>
  <ToggleGroupRoot class="toggle" type="single" aria-label="Chart range" :model-value="String(range)" @update:model-value="(next) => next && (range = Number(next))">
    <ToggleGroupItem v-for="[days, label] in choices" :key="days" :value="String(days)">{{ label }}</ToggleGroupItem>
  </ToggleGroupRoot>
</template>
