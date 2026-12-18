# franking

A [invio](https://github.com/kittendevv/Invio) sidecar project that allows me to perform various actions very fast.

- send invoice as an email attachment and mark invoice as sent
- mark invoice as paid
- public order form (order.bouni.de) that creates a draft invoice in Invio, including shipping costs from Sendcloud rounded up to the next full euro
- stock of the goods in the Stock tab: book in new goods, correct after counting. Order form orders and sent Invio invoices are subtracted, voided ones returned. The order form shows the available pieces and refuses sold out products.
  Per product it shows the reserved pieces (invoices not complete yet) and the shipped ones (invoices marked complete).
  Invio's invoices are watched for changes every 30 seconds (`INVOICE_WATCH_INTERVAL`), a change updates the stock and the open page right away
- bookkeeping in the Bookkeeping tab: paid Invio invoices count as income in the year they were paid, plus manual income and expense entries with uploaded receipts (PDF, PNG, JPEG). A PDF report per year for the tax advisor, optionally with the receipts appended
- create shipping labels via [Sendcloud](https://www.sendcloud.com/)
  - DHL Kleinpaket for shipments within Germany
  - DHL Warenpost International Premium (with tracking) for international shipments
  - the default method can be overridden per invoice
  - the tracking link is emailed to the customer, the text is editable in the Settings tab (`{tracking_link}` marks where the link goes)
  - the shipment status is checked every 5 minutes (`TRACKING_CHECK_INTERVAL`), shown in the invoice list and sent as ntfy notification when it changes
- sending an invoice that already went out asks whether to send it again or a payment reminder (only for unpaid invoices, with its own text and the invoice attached again, the status stays unchanged)
- the texts of the invoice, payment reminder and tracking emails are editable in the Settings tab, with placeholders like `{name}` and `{invoice_number}`
- print the DHL labels on a Brother QL-1110NWB (DK-11247, 103x164mm)
- buy an Internetmarke (Großbrief, Germany only) for an Invio customer or a manually entered address and print it on a Brother QL-710W (DK-22225, 38mm endless)
- print the invoice on paper
- Integration with PayPal and Sparkasse (via FinTS) to fetch the latest payment data and update the payment status with that data
  - checked automatically every 10 minutes (`PAYMENT_CHECK_INTERVAL`), with a ntfy notification for every received payment
  - payments without invoice number are matched by the customer's email (PayPal) or name, when the amount equals the invoice total and the match is unambiguous

All data is read via the Invio API.

The whole project is rather hacky and not really customizable, but maybe someone finds it useful anyway :-)

<img width="1769" height="939" alt="franking" src="https://github.com/user-attachments/assets/056f9029-0882-4655-a59c-675816515259" />

The tech stack:

 - [FastAPI](https://fastapi.tiangolo.com/)
 - [Vue3](https://vuejs.org/)
 - [Vuetify](https://vuetifyjs.com/)
 - [Sendcloud API v3](https://sendcloud.dev/)
 - [python-inema](https://codeberg.org/gms/python-inema)
 - [brother_ql](https://github.com/pklaus/brother_ql)
 - [python-fints](github.com/raphaelm/python-fints)

