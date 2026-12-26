<script setup lang="ts">
import { NumberFieldDecrement, NumberFieldIncrement, NumberFieldInput, NumberFieldRoot } from "reka-ui";
import type { Topic } from "../help";
import { ref } from "vue";
import HelpTip from "./HelpTip.vue";

withDefaults(defineProps<{ label: string; unit?: string; min: number; max: number; step?: number; decimals?: number; help?: Topic }>(), { step: 1 });
const value = defineModel<number>({ required: true });
/** The value while the player is in the box, so that new prices can't replace what they are typing. */
const typing = ref<number | null>(null);
function change(next: number | undefined) {
  if (!Number.isFinite(next)) return;
  value.value = next!;
  if (typing.value !== null) typing.value = next!;
}
</script>

<template>
  <NumberFieldRoot class="number-field" :model-value="typing ?? value" :min :max :step :step-snapping="false" :format-options="decimals ? { minimumFractionDigits: decimals, maximumFractionDigits: decimals } : undefined" @update:model-value="change">
    <span class="label">{{ label }}<HelpTip v-if="help" :topic="help" /></span>
    <span class="number-box">
      <NumberFieldInput :aria-label="unit ? `${label}, ${unit}` : label" @focus="typing = value" @blur="typing = null" />
      <span v-if="unit" class="unit">{{ unit }}</span>
      <NumberFieldDecrement :aria-label="`Less, ${label}`">−</NumberFieldDecrement>
      <NumberFieldIncrement :aria-label="`More, ${label}`">+</NumberFieldIncrement>
    </span>
  </NumberFieldRoot>
</template>
