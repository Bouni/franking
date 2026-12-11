<script setup lang="ts">
import { storeToRefs } from "pinia";
import { computed, ref } from "vue";
import dhlIcon from "@/assets/DHL.svg";
import ExtraLabelDialog from "@/components/ExtraLabelDialog.vue";
import { useAppStore } from "@/store/app";

// Buys the shipping label of a paid invoice. Once the invoice has a label
// (or is complete) it buys an extra label instead, for goods sent later
// without an invoice of their own, after asking.
const props = defineProps<{
  invoice: any;
}>();

const countryCode = computed(
  () => props.invoice.customer?.countryCode?.toUpperCase() ?? "",
);
// Country the parcel goes to, e.g. RE for a French address on Réunion
const shipTo = computed(
  () => props.invoice.shipTo?.toUpperCase() || countryCode.value,
);

// DHL Kleinpaket within Germany, DHL Warenpost International Premium otherwise
const national = computed(() => countryCode.value === "DE");

// No DHL product via Sendcloud for these countries, the label is bought manually
const MANUAL_COUNTRIES = new Set(["US"]);
const manual = computed(() => MANUAL_COUNTRIES.has(countryCode.value));
const manualDialog = ref(false);

// Parcels to these countries can be declared as a gift in the customs
// data, ask first
const GIFT_COUNTRIES = new Set(["GB", "RE"]);
const askGift = computed(() => GIFT_COUNTRIES.has(shipTo.value));
const giftDialog = ref(false);

// The next label is an extra one: the invoice has its label already, or is
// complete (shipped without a label from here)
const extra = computed(
  () => !!props.invoice.label || props.invoice.status === "complete",
);
const extraQuestion = ref(false);
const extraDialog = ref(false);

// Labels to manual countries are bought elsewhere, the hint shows when it's
// time to ship
const disabled = computed(() =>
  manual.value
    ? props.invoice.status !== "paid"
    : !extra.value && props.invoice.status !== "paid",
);

const tooltip = computed(() => {
  if (manual.value) {
    return "DHL Paket 2kg, buy the label manually";
  }
  if (extra.value) {
    return "Purchase an extra label, for goods sent without an invoice";
  }
  return national.value
    ? "Purchase DHL Kleinpaket"
    : "Purchase DHL Warenpost International Premium";
});

const store = useAppStore();
const { isLoading } = storeToRefs(store);
const { createLabel } = store;

const loading = computed(
  () =>
    ["createLabel", "createExtraLabel"].includes(
      isLoading.value?.action ?? "",
    ) && isLoading.value?.id === props.invoice.id,
);

function purchase() {
  if (manual.value) {
    manualDialog.value = true;
  } else if (extra.value) {
    extraQuestion.value = true;
  } else if (askGift.value) {
    giftDialog.value = true;
  } else {
    createLabel(props.invoice.id);
  }
}

function purchaseWith(gift: boolean) {
  giftDialog.value = false;
  createLabel(props.invoice.id, gift);
}

function purchaseExtra() {
  extraQuestion.value = false;
  extraDialog.value = true;
}
</script>

<template>
  <v-tooltip location="top" :text="tooltip">
    <template #activator="{ props: tooltipProps }">
      <!-- The plus marks an extra label -->
      <v-badge
        color="#d40511"
        icon="mdi-plus"
        :model-value="extra && !manual"
        offset-x="6"
        offset-y="6"
      >
        <v-btn
          v-bind="tooltipProps"
          class="ma-1 dhl-button"
          color="#ffcc00"
          :disabled="disabled"
          icon
          :loading="loading"
          variant="flat"
          @click="purchase"
        >
          <v-img alt="DHL" :src="dhlIcon" width="34" />
        </v-btn>
      </v-badge>
    </template>
  </v-tooltip>

  <v-dialog v-model="manualDialog" max-width="520">
    <v-card prepend-icon="mdi-truck-alert" title="Manual shipping label">
      <v-card-text>
        <p>
          Sendcloud offers no DHL product for shipments to
          <strong>{{ countryCode }}</strong
          >, so this label can't be bought here.
        </p>

        <p class="mt-3">
          Please purchase a DHL shipping label for a
          <strong>"2kg Paket"</strong> manually and attach it to the parcel. The
          customer was charged a fixed shipping price for this.
        </p>
      </v-card-text>

      <v-card-actions>
        <v-spacer />

        <v-btn color="primary" variant="flat" @click="manualDialog = false">
          Got it
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>

  <v-dialog v-model="giftDialog" max-width="520">
    <v-card prepend-icon="mdi-gift" title="Ship as a gift?">
      <v-card-text>
        This parcel goes to
        <strong>{{ countryCode }}</strong> and needs a customs declaration.
        Should it be declared as a gift instead of a sale?
      </v-card-text>

      <v-card-actions>
        <v-btn @click="giftDialog = false">Cancel</v-btn>
        <v-spacer />

        <v-btn
          color="primary"
          prepend-icon="mdi-cart"
          variant="outlined"
          @click="purchaseWith(false)"
        >
          No, sale
        </v-btn>

        <v-btn
          color="primary"
          prepend-icon="mdi-gift"
          variant="flat"
          @click="purchaseWith(true)"
        >
          Yes, gift
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>

  <v-dialog v-model="extraQuestion" max-width="520">
    <v-card prepend-icon="mdi-package-variant-plus" title="Extra label?">
      <v-card-text>
        <template v-if="invoice.label">
          Invoice <strong>{{ invoice.invoiceNumber }}</strong> already has a
          shipping label.
        </template>

        <template v-else>
          Invoice <strong>{{ invoice.invoiceNumber }}</strong> is complete.
        </template>
        Purchase an extra label to {{ invoice.customer?.name }}, for goods sent
        without an invoice of their own?
      </v-card-text>

      <v-card-actions>
        <v-btn @click="extraQuestion = false">Cancel</v-btn>
        <v-spacer />

        <v-btn
          color="primary"
          prepend-icon="mdi-package-variant-plus"
          variant="flat"
          @click="purchaseExtra"
        >
          Extra label
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>

  <ExtraLabelDialog v-model="extraDialog" :invoice="invoice" />
</template>

<style scoped>
/* Vuetify fades disabled buttons almost completely, keep the DHL button
   recognizable but clearly inactive: yellow and logo, desaturated */
.dhl-button.v-btn--disabled {
  background: #ffcc00 !important;
  filter: grayscale(0.85);
  opacity: 0.6;
}
</style>
