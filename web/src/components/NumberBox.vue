<script setup lang="ts">
import { NumberFieldDecrement, NumberFieldIncrement, NumberFieldInput, NumberFieldRoot } from "reka-ui";
import type { Topic } from "../help";
import HelpTip from "./HelpTip.vue";

withDefaults(defineProps<{ label: string; unit?: string; min: number; max: number; step?: number; decimals?: number; help?: Topic }>(), { step: 1 });
const value = defineModel<number>({ required: true });
</script>

<template>
  <NumberFieldRoot class="number-field" :model-value="value" :min :max :step :step-snapping="false" :format-options="decimals ? { minimumFractionDigits: decimals, maximumFractionDigits: decimals } : undefined" @update:model-value="(next) => Number.isFinite(next) && (value = next!)">
    <span class="label">{{ label }}<HelpTip v-if="help" :topic="help" /></span>
    <span class="number-box">
      <NumberFieldInput :aria-label="unit ? `${label}, ${unit}` : label" />
      <span v-if="unit" class="unit">{{ unit }}</span>
      <NumberFieldDecrement :aria-label="`Less, ${label}`">−</NumberFieldDecrement>
      <NumberFieldIncrement :aria-label="`More, ${label}`">+</NumberFieldIncrement>
    </span>
  </NumberFieldRoot>
</template>
