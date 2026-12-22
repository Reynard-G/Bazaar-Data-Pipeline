<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from "vue";

const props = defineProps<{ value: number; label: string }>();
const status = ref("Copy");
let timer: ReturnType<typeof setTimeout> | undefined;
function show(text: string) {
  clearTimeout(timer);
  status.value = text;
  if (text !== "Copy") timer = setTimeout(show, 2000, "Copy");
}
watch(() => props.value, () => show("Copy"));
onBeforeUnmount(() => clearTimeout(timer));

/** Browsers hide the clipboard from plain http pages, such as this one opened from another device. This older command still works there. */
function copyWithoutClipboard(text: string) {
  const focused = document.activeElement as HTMLElement | null, box = document.createElement("textarea");
  box.value = text;
  box.style.position = "fixed";
  document.body.append(box);
  box.select();
  const copied = document.execCommand("copy");
  box.remove();
  focused?.focus({ preventScroll: true });
  return copied;
}
async function copy() {
  const text = String(props.value);
  const copied = await navigator.clipboard?.writeText(text).then(() => true, () => false);
  show(copied || copyWithoutClipboard(text) ? "Copied" : "Failed");
}
</script>

<template><button class="copy" type="button" :aria-label="`${status === 'Failed' ? 'Failed to copy' : status} ${label}`" @click="copy">{{ status }}</button></template>
