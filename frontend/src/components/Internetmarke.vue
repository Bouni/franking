<template>
  <div class="d-flex align-center">
    <v-tooltip location="bottom" text="Portokasse balance">
      <template #activator="{ props: tooltipProps }">
        <v-chip
          v-bind="tooltipProps"
          color="#ffcc00"
          size="large"
          variant="flat"
        >
          {{ balance }}
          <template #prepend>
            <v-img
              alt="Deutsche Post"
              class="mr-2"
              :src="postIcon"
              width="32"
            />
          </template>
        </v-chip>
      </template>
    </v-tooltip>

    <v-tooltip location="top" text="Print an Internetmarke (Großbrief)">
      <template #activator="{ props }">
        <v-btn
          v-bind="props"
          class="ml-2"
          color="#ffcc00"
          icon="mdi-email-plus"
          size="small"
          variant="flat"
          @click="openDialog"
        />
      </template>
    </v-tooltip>
  </div>

  <v-dialog v-model="dialog" max-width="500">
    <v-card title="Internetmarke Großbrief (1.80 €, Germany only)">
      <v-card-text>
        <v-autocomplete
          v-model="customerId"
          clearable
          :item-title="customerTitle"
          item-value="id"
          :items="customers"
          label="Invio customer"
          :loading="loadingCustomers"
          prepend-inner-icon="mdi-account-search"
        >
          <template #item="{ props, item }">
            <v-list-item
              v-bind="props"
              :subtitle="`${item.address}, ${item.postalCode} ${item.city}`"
            />
          </template>
        </v-autocomplete>

        <div v-if="selectedCustomer" class="ml-2">
          {{ selectedCustomer.name }}<br />
          {{ selectedCustomer.address }}<br />
          {{ selectedCustomer.postalCode }} {{ selectedCustomer.city }}
        </div>

        <v-form v-else ref="form">
          <div class="text-caption mb-2">
            No customer selected, enter an address:
          </div>

          <v-text-field
            v-model="address.name"
            label="Name"
            :rules="[rules.required]"
          />

          <v-text-field
            v-model="address.address"
            label="Street and number"
            :rules="[rules.required]"
          />

          <v-row>
            <v-col cols="4">
              <v-text-field
                v-model="address.postcode"
                label="Postcode"
                :rules="[rules.required, rules.postcode]"
              />
            </v-col>

            <v-col cols="8">
              <v-text-field
                v-model="address.city"
                label="City"
                :rules="[rules.required]"
              />
            </v-col>
          </v-row>
        </v-form>
      </v-card-text>

      <v-card-actions>
        <v-spacer />
        <v-btn @click="dialog = false">Cancel</v-btn>

        <v-btn
          color="primary"
          :loading="isLoading?.action === 'buyInternetmarke'"
          prepend-icon="mdi-printer"
          variant="flat"
          @click="buy"
        >
          Buy & print
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<script setup lang="ts">
import { storeToRefs } from "pinia";
import { computed, onMounted, ref } from "vue";
import postIcon from "@/assets/Post.svg";
import { formatPrice } from "@/invoice";
import api from "@/plugins/axios";
import { useAppStore } from "@/store/app";

interface Customer {
  id: string;
  name: string;
  contactName: string;
  address: string;
  postalCode: string;
  city: string;
}

const appStore = useAppStore();
const { internetmarke, isLoading } = storeToRefs(appStore);
const { fetchBalance, buyInternetmarke, showToast } = appStore;

const balance = computed(() =>
  internetmarke.value.balance === null
    ? "–"
    : formatPrice(internetmarke.value.balance / 100),
);

const dialog = ref(false);
const form = ref();
const customers = ref<Customer[]>([]);
const loadingCustomers = ref(false);
const customerId = ref<string | null>(null);
const address = ref({ name: "", address: "", postcode: "", city: "" });

const rules = {
  required: (v: string) => !!v?.trim() || "Required",
  postcode: (v: string) => /^\d{5}$/.test(v?.trim()) || "5 digits",
};

const selectedCustomer = computed(() =>
  customers.value.find((c) => c.id === customerId.value),
);

function customerTitle(c: Customer) {
  return c.contactName ? `${c.name} (${c.contactName})` : c.name;
}

async function openDialog() {
  customerId.value = null;
  address.value = { name: "", address: "", postcode: "", city: "" };
  dialog.value = true;
  loadingCustomers.value = true;
  try {
    const response = await api.get("/internetmarke/customers");
    customers.value = response.data.customers;
  } catch (error: any) {
    // An address can still be entered by hand
    showToast(
      `Error fetching customers: ${error.message || "Error fetching customers"}`,
      "#ff595e",
      10,
    );
  } finally {
    loadingCustomers.value = false;
  }
}

async function buy() {
  let ok;
  if (customerId.value) {
    ok = await buyInternetmarke({ customer_id: customerId.value });
  } else {
    const { valid } = await form.value.validate();
    if (!valid) {
      return;
    }
    ok = await buyInternetmarke({ address: address.value });
  }
  if (ok) {
    dialog.value = false;
  }
}

onMounted(() => {
  fetchBalance();
});
</script>
