<script setup lang="ts">
import { storeToRefs } from "pinia";
import TrackingStatus from "@/components/TrackingStatus.vue";
import { useAppStore } from "@/store/app";

// Extra labels of an invoice (see ExtraLabelButton), with their contents,
// tracking and cancel, printed with the invoice's print button
defineProps<{
  labels: any[] | undefined;
}>();

const store = useAppStore();
const { isLoading } = storeToRefs(store);
const { cancelLabel } = store;

function contents(label: any) {
  return (label.items ?? [])
    .map((i: any) => `${i.quantity} × ${i.description}`)
    .join(", ");
}

function confirmCancel(id: string) {
  if (window.confirm(`Cancel the extra shipping label ${id}?`)) {
    cancelLabel(id);
  }
}
</script>

<template>
  <div v-if="labels?.length" class="extra-labels">
    <div
      v-for="(label, index) in labels"
      :key="label.id"
      class="d-flex align-center ga-1 mt-1"
    >
      <v-tooltip
        location="top"
        :text="label.printed ? `${contents(label)} · printed` : contents(label)"
      >
        <template #activator="{ props: tooltipProps }">
          <v-chip
            v-bind="tooltipProps"
            :color="label.printed ? 'success' : undefined"
            :prepend-icon="
              label.printed ? 'mdi-printer-check' : 'mdi-package-variant-plus'
            "
            size="small"
            variant="tonal"
          >
            Extra {{ index + 1 }}
          </v-chip>
        </template>
      </v-tooltip>

      <TrackingStatus :invoice-number="label.id" :label="label" />

      <v-btn
        color="#e63946"
        density="comfortable"
        icon="mdi-cancel"
        :loading="
          isLoading?.action === 'cancelLabel' && isLoading?.id === label.id
        "
        size="small"
        title="Cancel extra shipping label"
        variant="text"
        @click="confirmCancel(label.id)"
      />
    </div>
  </div>
</template>

<style scoped>
.extra-labels {
  min-width: 0;
  max-width: 100%;
}
</style>
