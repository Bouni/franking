<script setup lang="ts">
import { storeToRefs } from "pinia";
import { computed } from "vue";
import LabelActionButton from "@/components/LabelActionButton.vue";
import { formatDateTime, type InvoiceLabel, invoiceLabels } from "@/labels";
import { useAppStore } from "@/store/app";

// Prints a shipping label of an invoice, labels printed already are marked
const props = defineProps<{
  invoice: any;
}>();

const store = useAppStore();
const { isLoading } = storeToRefs(store);
const { printLabel } = store;

const labels = computed(() => invoiceLabels(props.invoice));

const allPrinted = computed(
  () => labels.value.length > 0 && labels.value.every((l) => l.label.printed),
);

const loading = computed(
  () =>
    isLoading.value?.action === "printLabel" &&
    labels.value.some((l) => l.id === isLoading.value?.id),
);

const tooltip = computed(() => {
  if (labels.value.length > 1) {
    return "Print a shipping label";
  }
  const printed = labels.value[0]?.label.printed;
  return printed
    ? `Print shipping label again (printed ${formatDateTime(printed)})`
    : "Print shipping label";
});

// Printing a label twice is usually a mistake, ask first
function print(label: InvoiceLabel) {
  if (
    label.label.printed &&
    !window.confirm(
      `${label.title} (${label.subtitle}) was already printed on ` +
        `${formatDateTime(label.label.printed)}. Print it again?`,
    )
  ) {
    return;
  }
  printLabel(label.id);
}
</script>

<template>
  <LabelActionButton
    :badge="allPrinted ? { icon: 'mdi-check', color: 'success' } : null"
    color="#ff924c"
    icon="mdi-printer"
    :labels="labels"
    :loading="loading"
    menu-title="Print shipping label"
    :tooltip="tooltip"
    @pick="print"
  >
    <template #prepend="{ label }">
      <v-icon
        :color="label.label.printed ? 'success' : undefined"
        :icon="label.label.printed ? 'mdi-printer-check' : 'mdi-printer'"
      />
    </template>

    <template #append="{ label }">
      <span v-if="label.label.printed" class="text-success">
        printed {{ formatDateTime(label.label.printed) }}
      </span>
    </template>
  </LabelActionButton>
</template>
