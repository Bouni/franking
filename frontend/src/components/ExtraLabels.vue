<script setup lang="ts">
import TrackingStatus from "@/components/TrackingStatus.vue";
import { labelContents } from "@/labels";

// Extra labels of an invoice (see ExtraLabelDialog), with their contents and
// tracking. Printed, cancelled and tracked with the invoice's buttons.
defineProps<{
  labels: any[] | undefined;
}>();

const contents = labelContents;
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
    </div>
  </div>
</template>

<style scoped>
.extra-labels {
  min-width: 0;
  max-width: 100%;
}
</style>
