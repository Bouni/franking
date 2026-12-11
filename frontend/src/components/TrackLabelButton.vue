<script setup lang="ts">
import { computed } from "vue";
import LabelActionButton from "@/components/LabelActionButton.vue";
import { type InvoiceLabel, invoiceLabels } from "@/labels";

// Opens the carrier tracking of a shipping label of an invoice
const props = defineProps<{
  invoice: any;
}>();

const labels = computed(() =>
  invoiceLabels(props.invoice).map((l) => ({
    ...l,
    disabled: !l.label.tracking_url,
  })),
);

function track(label: InvoiceLabel) {
  window.open(label.label.tracking_url, "_blank", "noopener");
}
</script>

<template>
  <LabelActionButton
    color="#00918e"
    icon="mdi-truck-fast"
    :labels="labels"
    menu-title="Track shipment"
    :tooltip="labels.length > 1 ? 'Track a shipment' : 'Track shipment'"
    @pick="track"
  >
    <template #append="{ label }">
      <span v-if="label.disabled">no tracking</span>
      <span v-else>{{ label.label.tracking?.description }}</span>
    </template>
  </LabelActionButton>
</template>
