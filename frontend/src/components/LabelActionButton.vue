<script setup lang="ts">
import type { LabelChoice } from "@/labels";
import { computed, mergeProps } from "vue";

// Button for an action on the labels of an invoice (print, cancel, track):
// with one label it acts directly, with several it shows a selection
const props = defineProps<{
  labels: LabelChoice[];
  icon: string;
  color: string;
  tooltip: string;
  menuTitle: string;
  loading?: boolean;
  // Small badge on the button, e.g. a check or a remaining time
  badge?: { icon?: string; content?: string; color: string } | null;
}>();

const emit = defineEmits<{ pick: [label: LabelChoice] }>();

const enabled = computed(() => props.labels.filter((l) => !l.disabled));
const menu = computed(() => props.labels.length > 1);

function click() {
  if (!menu.value && enabled.value.length === 1) {
    emit("pick", enabled.value[0]!);
  }
}
</script>

<template>
  <v-menu :disabled="!menu" location="bottom">
    <template #activator="{ props: menuProps }">
      <v-tooltip location="top" :text="tooltip">
        <template #activator="{ props: tooltipProps }">
          <v-badge
            :color="badge?.color"
            :content="badge?.content"
            :icon="badge?.icon"
            :model-value="!!badge"
            offset-x="6"
            offset-y="6"
          >
            <!-- A span, disabled buttons don't show tooltips -->
            <span v-bind="mergeProps(menuProps, tooltipProps)">
              <v-btn
                class="ma-1"
                :color="enabled.length === 0 ? undefined : color"
                :disabled="enabled.length === 0"
                :icon="icon"
                :loading="loading"
                :variant="enabled.length === 0 ? 'tonal' : 'flat'"
                @click="click"
              />
            </span>
          </v-badge>
        </template>
      </v-tooltip>
    </template>

    <v-list density="compact" max-width="380">
      <v-list-subheader>{{ menuTitle }}</v-list-subheader>

      <v-list-item
        v-for="label in labels"
        :key="label.id"
        :disabled="label.disabled"
        :subtitle="label.subtitle"
        :title="label.title"
        @click="emit('pick', label)"
      >
        <template #prepend>
          <slot :label="label" name="prepend">
            <v-icon :icon="icon" />
          </slot>
        </template>

        <template #append>
          <span class="text-caption text-no-wrap ml-2">
            <slot :label="label" name="append" />
          </span>
        </template>
      </v-list-item>
    </v-list>
  </v-menu>
</template>
