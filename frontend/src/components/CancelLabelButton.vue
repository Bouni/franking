<script setup lang="ts">
import { storeToRefs } from "pinia";
import { computed } from "vue";
import LabelActionButton from "@/components/LabelActionButton.vue";
import {
  formatDateTime,
  formatLeft,
  type InvoiceLabel,
  invoiceLabels,
  msLeft,
  now,
} from "@/labels";
import { useAppStore } from "@/store/app";

// Cancels a shipping label of an invoice. DHL labels can only be cancelled
// shortly after they were bought (cancel_until from the backend, see
// cancel_deadline there), the remaining time is shown.
const props = defineProps<{
  invoice: any;
}>();

const store = useAppStore();
const { isLoading } = storeToRefs(store);
const { cancelLabel } = store;

const labels = computed(() =>
  invoiceLabels(props.invoice).map((l) => ({
    ...l,
    left: msLeft(l.label.cancel_until, now.value),
    disabled: msLeft(l.label.cancel_until, now.value) <= 0,
  })),
);

// Shortest remaining time of the labels that can still be cancelled
const soonest = computed(() => {
  const left = labels.value.filter((l) => !l.disabled).map((l) => l.left);
  return left.length > 0 ? Math.min(...left) : null;
});

const loading = computed(
  () =>
    isLoading.value?.action === "cancelLabel" &&
    labels.value.some((l) => l.id === isLoading.value?.id),
);

// Remaining time shown as a warning below this
const SOON = 30 * 60_000;

const badge = computed(() =>
  soonest.value === null
    ? null
    : {
        content: formatLeft(soonest.value, true),
        color: soonest.value < SOON ? "warning" : "grey-darken-1",
      },
);

const tooltip = computed(() => {
  if (labels.value.length > 1) {
    return "Cancel a shipping label";
  }
  const label = labels.value[0];
  if (!label) {
    return "Cancel shipping label";
  }
  return label.disabled
    ? `Can't be cancelled any more, the deadline was ${formatDateTime(label.label.cancel_until)}`
    : `Cancel shipping label, ${formatLeft(label.left)} left (until ${formatDateTime(label.label.cancel_until)})`;
});

function cancel(label: InvoiceLabel) {
  if (window.confirm(`Cancel the ${label.title.toLowerCase()} ${label.id}?`)) {
    cancelLabel(label.id);
  }
}
</script>

<template>
  <LabelActionButton
    :badge="badge"
    color="#e63946"
    icon="mdi-cancel"
    :labels="labels"
    :loading="loading"
    menu-title="Cancel shipping label"
    :tooltip="tooltip"
    @pick="cancel"
  >
    <template #append="{ label }">
      <span v-if="label.disabled">expired</span>

      <span
        v-else
        :class="{
          'text-warning': msLeft(label.label.cancel_until, now) < SOON,
        }"
      >
        {{ formatLeft(msLeft(label.label.cancel_until, now)) }} left
      </span>
    </template>
  </LabelActionButton>
</template>
