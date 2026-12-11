import { ref } from "vue";

// The shipping labels of an invoice: its own label and the extra labels
// (goods sent later without an invoice of their own), for the print, cancel
// and track buttons
export interface InvoiceLabel {
  // Label id for the API: the invoice number, or INV-1.extra-1
  id: string;
  title: string;
  subtitle: string;
  // Label metadata from the backend (printed, cancel_until, tracking_url, …)
  label: any;
}

// An entry of a label selection, disabled ones are shown but can't be picked
export interface LabelChoice extends InvoiceLabel {
  disabled?: boolean;
}

export function labelContents(label: any): string {
  return (label.items ?? [])
    .map((i: any) => `${i.quantity} × ${i.description}`)
    .join(", ");
}

export function invoiceLabels(invoice: any): InvoiceLabel[] {
  return [
    ...(invoice.label
      ? [
          {
            id: invoice.invoiceNumber,
            title: "Shipping label",
            subtitle: invoice.invoiceNumber,
            label: invoice.label,
          },
        ]
      : []),
    ...(invoice.extraLabels ?? []).map((label: any, index: number) => ({
      id: label.id,
      title: `Extra ${index + 1}`,
      subtitle: labelContents(label),
      label,
    })),
  ];
}

export function formatDateTime(value: string): string {
  return new Date(value).toLocaleString("de-DE", {
    dateStyle: "short",
    timeStyle: "short",
  });
}

// Current time for countdowns, updated every 30 seconds
export const now = ref(Date.now());
setInterval(() => {
  now.value = Date.now();
}, 30_000);

// Milliseconds left until a time, negative once it has passed
export function msLeft(until: string | undefined, at: number): number {
  return until ? new Date(until).getTime() - at : -1;
}

// Remaining time, long ("12 d 4 h") or short ("12d") for badges
export function formatLeft(ms: number, short = false): string {
  const minutes = Math.floor(ms / 60_000);
  const days = Math.floor(minutes / 1440);
  const hours = Math.floor((minutes % 1440) / 60);
  if (short) {
    if (days > 0) {
      return `${days}d`;
    }
    return hours > 0 ? `${hours}h` : `${minutes}m`;
  }
  if (days > 0) {
    return `${days} d ${hours} h`;
  }
  return hours > 0 ? `${hours} h ${minutes % 60} min` : `${minutes} min`;
}
