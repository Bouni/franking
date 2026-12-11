<script setup lang="ts">
import { storeToRefs } from "pinia";
import { computed, ref, watch } from "vue";
import { useDisplay } from "vuetify";
import { useAppStore } from "@/store/app";

// Buys another label to the customer of an invoice, for goods sent later
// without an invoice of their own (e.g. a missing part). Opened by the DHL
// button (ShippingButton).
const props = defineProps<{
  invoice: any;
}>();

const dialog = defineModel<boolean>({ default: false });

const { xs } = useDisplay();
const store = useAppStore();
const { stock, isLoading } = storeToRefs(store);
const { fetchStock, createExtraLabel } = store;

// Pieces to send per product id
const quantities = ref<Record<string, number>>({});

// Goods to pick from, the products of this invoice first
const products = computed(() => {
  const onInvoice = new Set(
    (props.invoice.items ?? []).map((i: any) => i.productId),
  );
  return (stock.value?.products ?? []).toSorted(
    (a, b) =>
      Number(onInvoice.has(b.id)) - Number(onInvoice.has(a.id)) ||
      a.name.localeCompare(b.name),
  );
});

const items = computed(() =>
  Object.entries(quantities.value)
    .filter(([, quantity]) => Number.isInteger(quantity) && quantity > 0)
    .map(([productId, quantity]) => ({ productId, quantity })),
);

const saving = computed(
  () =>
    isLoading.value?.action === "createExtraLabel" &&
    isLoading.value?.id === props.invoice.id,
);

watch(dialog, (open) => {
  if (open) {
    quantities.value = {};
    // Always reload, the goods or their stock may have changed
    fetchStock();
  }
});

async function purchase() {
  if (await createExtraLabel(props.invoice.id, items.value)) {
    dialog.value = false;
  }
}
</script>

<template>
  <v-dialog v-model="dialog" :fullscreen="xs" max-width="520" scrollable>
    <v-card
      prepend-icon="mdi-package-variant-plus"
      :subtitle="`To ${invoice.customer?.name}, ${invoice.invoiceNumber}`"
      title="Extra shipping label"
    >
      <v-divider />

      <v-card-text>
        <p class="mb-4">
          Pick what goes into the parcel. The label weight is calculated from
          it, and the goods are taken out of the stock. Outside the EU the
          contents are declared as a gift.
        </p>

        <div
          v-if="products.length === 0 && isLoading?.action === 'fetchStock'"
          class="py-6 text-center"
        >
          <v-progress-circular color="primary" indeterminate />
        </div>

        <div
          v-for="p in products"
          :key="p.id"
          class="d-flex align-center ga-2 mb-2"
        >
          <div class="flex-grow-1 text-truncate">
            {{ p.name }}
            <div
              v-if="p.stock !== null"
              class="text-caption text-medium-emphasis"
            >
              {{ p.stock }} in stock
            </div>
          </div>

          <v-number-input
            v-model="quantities[p.id]"
            control-variant="split"
            density="compact"
            hide-details
            :min="0"
            style="max-width: 150px"
          />
        </div>
      </v-card-text>

      <v-divider />

      <v-card-actions>
        <v-btn @click="dialog = false">Cancel</v-btn>
        <v-spacer />

        <v-btn
          color="primary"
          :disabled="items.length === 0"
          :loading="saving"
          prepend-icon="mdi-cart"
          variant="flat"
          @click="purchase"
        >
          Buy label
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>
