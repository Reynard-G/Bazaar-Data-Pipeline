import { onBeforeUnmount, onMounted, ref, type Ref } from "vue";

export function useWidth(element: Ref<HTMLElement | null>) {
  const width = ref(0);
  const observer = new ResizeObserver(([entry]) => (width.value = Math.floor(entry?.contentRect.width ?? 0)));
  onMounted(() => element.value && observer.observe(element.value));
  onBeforeUnmount(() => observer.disconnect());
  return width;
}

/** Round axis steps, each with a label short enough for the gutter. */
export function ticks(low: number, high: number, count: number): [value: number, label: string][] {
  const raw = (high - low) / count, unit = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((factor) => factor * unit).find((size) => size >= raw)!;
  const [scale, suffix] = high >= 1e6 ? [1e6, "M"] : high >= 1e4 ? [1e3, "K"] : [1, ""];
  const digits = Math.max(0, -Math.floor(Math.log10(step / scale) + 1e-9));
  const list: [number, string][] = [];
  for (let value = Math.ceil(low / step) * step; value <= high + step * 1e-6; value += step)
    list.push([value, (value / scale).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits }).replace("-", "−") + suffix]);
  return list;
}
