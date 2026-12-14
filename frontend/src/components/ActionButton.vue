<script setup lang="ts">
import { storeToRefs } from "pinia";
import { type LoadingState, useAppStore } from "@/store/app";

defineProps<{
  icon: string;
  color: string;
  tooltip: string;
  action: LoadingState["action"];
  actionId: string | number;
  disabled?: boolean;
  variant?: "flat" | "tonal" | "outlined" | "text";
  // Small number on the button, hidden when empty
  badge?: number | string;
  badgeColor?: string;
}>();

const emit = defineEmits(["click"]);

const store = useAppStore();
const { isLoading } = storeToRefs(store);
</script>

<template>
  <v-tooltip location="top" :text="tooltip">
    <template #activator="{ props: tooltipProps }">
      <v-badge
        :color="badgeColor"
        :content="badge"
        :model-value="!!badge"
        offset-x="6"
        offset-y="6"
      >
        <v-btn
          v-bind="tooltipProps"
          class="ma-1"
          :color="disabled ? undefined : color"
          :disabled="disabled"
          :icon="icon"
          :loading="isLoading?.action === action && isLoading?.id === actionId"
          :variant="disabled ? 'tonal' : (variant ?? 'flat')"
          @click="emit('click')"
        />
      </v-badge>
    </template>
  </v-tooltip>
</template>
