<script setup lang="ts">
import { storeToRefs } from "pinia";
import { computed, ref } from "vue";
import { useDisplay } from "vuetify";
import dhlIcon from "@/assets/DHL.svg";
import { useAppStore } from "@/store/app";

// Another label to the customer of an invoice, for goods sent later without
// an invoice of their own (e.g. a missing part)
const props = defineProps<{
  invoice: any;
}>();

// No DHL product via Sendcloud for these countries, see ShippingButton
const MANUAL_COUNTRIES = new Set(["US"]);
const manual = computed(() =>
  MANUAL_COUNTRIES.has(props.invoice.customer?.countryCode?.toUpperCase()),
);

const { xs } = useDisplay();
const store = useAppStore();
const { stock, isLoading } = storeToRefs(store);
const { fetchStock, createExtraLabel } = store;

const dialog = ref(false);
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

function open() {
  quantities.value = {};
  dialog.value = true;
  // Always reload, the goods or their stock may have changed
  fetchStock();
}

async function purchase() {
  if (await createExtraLabel(props.invoice.id, items.value)) {
    dialog.value = false;
  }
}
</script>

<template>
  <!-- The DHL button of the invoice label, with a plus -->
  <v-tooltip
    location="top"
    :text="
      manual
        ? 'No extra labels to this country, buy the label manually'
        : 'Extra shipping label, for goods sent later without an invoice'
    "
  >
    <template #activator="{ props: tooltipProps }">
      <v-badge
        color="#d40511"
        icon="mdi-plus"
        :model-value="!manual"
        offset-x="6"
        offset-y="6"
      >
        <v-btn
          v-bind="tooltipProps"
          class="ma-1 dhl-button"
          color="#ffcc00"
          :disabled="manual"
          icon
          :loading="saving"
          variant="flat"
          @click="open"
        >
          <v-img alt="DHL" :src="dhlIcon" width="34" />
        </v-btn>
      </v-badge>
    </template>
  </v-tooltip>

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

<style scoped>
/* Same look as the DHL button in ShippingButton when disabled */
.dhl-button.v-btn--disabled {
  background: #ffcc00 !important;
  filter: grayscale(0.85);
  opacity: 0.6;
}
</style>
