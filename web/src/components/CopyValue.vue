<script setup lang="ts">
import { ref, watch } from "vue";

const props = defineProps<{ value: number; label: string }>();
const status = ref("Copy");
watch(() => props.value, () => (status.value = "Copy"));
async function copy() {
  try {
    await navigator.clipboard.writeText(String(props.value));
    status.value = "Copied";
  } catch {
    // Browsers only allow clipboard access on https, localhost and local files.
    status.value = "Couldn’t copy";
  }
}
</script>

<template><button class="copy" type="button" :aria-label="`${status} ${label}`" @click="copy">{{ status }}</button></template>
