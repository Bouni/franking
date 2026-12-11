<script setup lang="ts">
import { storeToRefs } from "pinia";
import { computed, mergeProps } from "vue";
import { useAppStore } from "@/store/app";

// Prints the shipping label of an invoice. With extra labels (see
// ExtraLabelButton) it asks which one, labels printed already are marked.
const props = defineProps<{
  invoice: any;
}>();

const store = useAppStore();
const { isLoading } = storeToRefs(store);
const { printLabel } = store;

interface PrintableLabel {
  id: string;
  title: string;
  subtitle: string;
  printed: string | null;
}

function contents(label: any) {
  return (label.items ?? [])
    .map((i: any) => `${i.quantity} × ${i.description}`)
    .join(", ");
}

const labels = computed<PrintableLabel[]>(() => [
  ...(props.invoice.label
    ? [
        {
          id: props.invoice.invoiceNumber,
          title: "Shipping label",
          subtitle: props.invoice.invoiceNumber,
          printed: props.invoice.label.printed ?? null,
        },
      ]
    : []),
  ...(props.invoice.extraLabels ?? []).map((label: any, index: number) => ({
    id: label.id,
    title: `Extra ${index + 1}`,
    subtitle: contents(label),
    printed: label.printed ?? null,
  })),
]);

const allPrinted = computed(
  () => labels.value.length > 0 && labels.value.every((l) => l.printed),
);

const loading = computed(
  () =>
    isLoading.value?.action === "printLabel" &&
    labels.value.some((l) => l.id === isLoading.value?.id),
);

function formatDateTime(value: string) {
  return new Date(value).toLocaleString("de-DE", {
    dateStyle: "short",
    timeStyle: "short",
  });
}

const tooltip = computed(() => {
  if (labels.value.length > 1) {
    return "Print a shipping label";
  }
  const printed = labels.value[0]?.printed;
  return printed
    ? `Print shipping label again (printed ${formatDateTime(printed)})`
    : "Print shipping label";
});

// Printing a label twice is usually a mistake, ask first
function print(label: PrintableLabel) {
  if (
    label.printed &&
    !window.confirm(
      `${label.title} (${label.subtitle}) was already printed on ` +
        `${formatDateTime(label.printed)}. Print it again?`,
    )
  ) {
    return;
  }
  printLabel(label.id);
}

function click() {
  if (labels.value.length === 1) {
    print(labels.value[0]!);
  }
}
</script>

<template>
  <v-menu :disabled="labels.length < 2" location="bottom">
    <template #activator="{ props: menuProps }">
      <v-tooltip location="top" :text="tooltip">
        <template #activator="{ props: tooltipProps }">
          <v-badge
            color="success"
            icon="mdi-check"
            :model-value="allPrinted"
            offset-x="6"
            offset-y="6"
          >
            <v-btn
              v-bind="mergeProps(menuProps, tooltipProps)"
              class="ma-1"
              :color="labels.length === 0 ? undefined : '#ff924c'"
              :disabled="labels.length === 0"
              icon="mdi-printer"
              :loading="loading"
              :variant="labels.length === 0 ? 'tonal' : 'flat'"
              @click="click"
            />
          </v-badge>
        </template>
      </v-tooltip>
    </template>

    <v-list density="compact" max-width="360">
      <v-list-subheader>Print shipping label</v-list-subheader>

      <v-list-item
        v-for="label in labels"
        :key="label.id"
        :subtitle="label.subtitle"
        :title="label.title"
        @click="print(label)"
      >
        <template #prepend>
          <v-icon
            :color="label.printed ? 'success' : undefined"
            :icon="label.printed ? 'mdi-printer-check' : 'mdi-printer'"
          />
        </template>

        <template #append>
          <span
            v-if="label.printed"
            class="text-caption text-success text-no-wrap ml-2"
          >
            printed {{ formatDateTime(label.printed) }}
          </span>
        </template>
      </v-list-item>
    </v-list>
  </v-menu>
</template>
