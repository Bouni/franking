<script setup lang="ts">
import paypalIcon from "@/assets/PayPal.svg";
import sparkasseIcon from "@/assets/Sparkasse.svg";
import ActionButton from "@/components/ActionButton.vue";
import CancelLabelButton from "@/components/CancelLabelButton.vue";
import PrintLabelButton from "@/components/PrintLabelButton.vue";
import ShippingButton from "@/components/ShippingButton.vue";
import SpeedDialButton from "@/components/SpeedDialButton.vue";
import TrackLabelButton from "@/components/TrackLabelButton.vue";
import { formatDateTime } from "@/labels";
import { useAppStore } from "@/store/app";

defineProps<{
  invoice: any;
  // Narrow screens: the groups wrap instead of overflowing
  compact?: boolean;
}>();

// The send dialog lives in the invoice list
const emit = defineEmits(["send"]);

const { markInvoicePaid, markInvoiceComplete, printInvoice } = useAppStore();

function sendTooltip(invoice: any): string {
  if (invoice.status === "draft") {
    return "Send invoice as e-mail";
  }
  const sent: string[] = invoice.reminders ?? [];
  if (sent.length === 0) {
    return "Send invoice again or a payment reminder";
  }
  return `Payment reminder sent ${sent.map((at) => formatDateTime(at)).join(" · ")}`;
}
</script>

<template>
  <div class="actions" :class="{ compact }">
    <!-- Invoice -->
    <div class="action-group">
      <ActionButton
        action="sendInvoice"
        :action-id="invoice.id"
        :badge="invoice.reminders?.length"
        badge-color="#d95d0f"
        color="#1982c4"
        :disabled="!invoice.customer.email"
        icon="mdi-email-fast"
        :tooltip="sendTooltip(invoice)"
        @click="emit('send', invoice)"
      />

      <ActionButton
        action="printInvoice"
        :action-id="invoice.id"
        color="#1982c4"
        :disabled="invoice.status !== 'paid'"
        icon="mdi-printer-outline"
        tooltip="Print invoice"
        @click="printInvoice(invoice.id)"
      />
    </div>

    <v-divider v-if="!compact" vertical />

    <!-- Payment -->
    <div class="action-group">
      <SpeedDialButton
        :action-id="invoice.id"
        :actions="[
          {
            icon: paypalIcon,
            color: 'white',
            action: 'markInvoicePaid',
            onClick: () => markInvoicePaid(invoice.id, 'PayPal'),
          },
          {
            icon: sparkasseIcon,
            color: 'white',
            action: 'markInvoicePaid',
            onClick: () => markInvoicePaid(invoice.id, 'Bank transfer'),
          },
        ]"
        color="#8ac926"
        :disabled="invoice.status !== 'sent'"
      />
    </div>

    <v-divider v-if="!compact" vertical />

    <!-- Shipping -->
    <div class="action-group">
      <ShippingButton :invoice="invoice" />

      <PrintLabelButton :invoice="invoice" />

      <CancelLabelButton :invoice="invoice" />

      <TrackLabelButton :invoice="invoice" />
    </div>

    <v-divider v-if="!compact" vertical />

    <!-- Done -->
    <div class="action-group">
      <ActionButton
        action="markInvoiceComplete"
        :action-id="invoice.id"
        color="#7209b7"
        :disabled="invoice.status !== 'paid'"
        icon="mdi-check"
        tooltip="Mark as complete"
        @click="markInvoiceComplete(invoice.id)"
      />
    </div>
  </div>
</template>

<style scoped>
.actions {
  display: flex;
  flex-wrap: nowrap;
  align-items: center;
  justify-content: center;
  gap: 8px;
}

.actions.compact {
  flex-wrap: wrap;
  justify-content: flex-start;
  gap: 0 4px;
}

.action-group {
  display: flex;
  flex-wrap: nowrap;
  align-items: center;
}

.actions .v-divider {
  align-self: stretch;
  margin-block: 12px;
}
</style>
