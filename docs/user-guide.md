# User guide

What you see depends on your role. If you open something you aren't allowed to use, the app says why and records the attempt.
Five wrong passwords lock an account for 15 minutes, and 20 idle minutes log you out.

1. [Who can do what](#who-can-do-what)
2. [Products, suppliers, locations and customers](#products-suppliers-locations-and-customers)
3. [Receive a delivery](#receive-a-delivery)
4. [Look after stock](#look-after-stock)
5. [Take and change orders](#take-and-change-orders)
6. [Send orders out](#send-orders-out)
7. [Flag and recall a batch](#flag-and-recall-a-batch)
8. [Trace a batch](#trace-a-batch)
9. [Reports](#reports)
10. [Users and history](#users-and-history)
11. [Try a whole recall with the demo data](#try-a-whole-recall-with-the-demo-data)

## Who can do what

| Role | Can do |
| --- | --- |
| Warehouse staff | Receive, transfer, withhold and take back stock, ask for adjustments, flag batches |
| Order and dispatch staff | Customers, orders, dispatches, returns, flag batches |
| Recall officer | Flag, trace, add notes, make and delete recall reports, see customer contacts |
| Operations manager | Everything above, plus approvals, recall decisions, history and letting others edit records |
| System administrator | Everything except the operations manager's decisions, plus user accounts and the archive |
| Executive | View the dashboard, stock, orders and reports, without customer contact details |
| Auditor | View stock, orders, recall cases, reports, history and the archive, without customer contact details |

A user can be limited to certain locations. They still see stock everywhere, but can only change it at their own.

## Products, suppliers, locations and customers

Open the list you need under **Records** or **Orders**, then choose the **New** button or open a record and choose **Edit**.

- Search by any part of a name. Products also search by SKU.
- Two products can't share a SKU. If you try, the app links to the existing one.
- Tick **Expiry date required** for food that needs one.
- Every record has an identifier, such as `SUP-004`, that never changes.
- A record in use can't be deleted. Untick **Active** instead. It leaves the lists you choose from and stays in the history.

## Receive a delivery

1. Choose **New receipt**. Fill in the supplier, product, the code printed on the goods, the quantity that arrived, the dates, the
   delivery reference and the destination.
2. If you know how much was ordered, enter it as **Quantity expected**. Only what arrived is added, and the difference is noted.
3. Choose **Confirm receipt**.

If the batch is already known, the delivery is added to it. If a required expiry date is missing, the delivery is saved but the batch
goes on hold until a manager opens it and corrects the date. The same delivery entered twice is refused.

## Look after stock

**Warehouse stock** shows each batch at each location: what is there, reserved, withheld and available. Open a batch for its history.

| To do this | On the batch page | What happens next |
| --- | --- | --- |
| Move stock | **Transfer** | It is in transit, and available nowhere, until the other location confirms it. |
| Confirm a transfer | Open the transfer, **Receive** | Enter what arrived and how much of it is damaged. A manager settles any difference. |
| Correct a count | **Adjust** | Nothing changes until an operations manager approves it. |
| Fix a wrong entry | **Correct**, beside that movement | The original line stays, with the correction after it. |
| Set aside damaged or suspect stock | **Withhold** | It stays in the total but can't be sold. |
| Settle withheld stock | Manager: **Withheld stock** | Release it with evidence, dispose of it, or return it to the supplier. |

**Reconciliation**, on the Warehouse stock page, adds up every movement again and lists any balance that doesn't match.

## Take and change orders

1. Choose **Orders**, then **New order**. Pick the customer, warehouse and date, and add products. The form shows what is available.
2. **Save draft** keeps it without reserving anything. **Confirm order** reserves stock.

If there is only part of what was asked for, that part is reserved and the rest shows as unallocated. If there is none of a product, the
order isn't confirmed. The message names the product and any batch that is held, recalled or out of date.

| The order is | You can |
| --- | --- |
| Draft | Edit it, confirm it or delete it |
| Pending | Change quantities, or cancel it. Either releases stock that isn't needed |
| Partially dispatched | Reduce what is still outstanding |
| Fully dispatched or cancelled | Only view it |

**Needs reallocation** means a reserved batch was held, recalled or passed its date. Choose **Reallocate stock** to use safe stock instead.

## Send orders out

1. Open the order and choose **Record dispatch**.
2. Batches are listed in the order to use them: earliest expiry first, or first received for goods without a date. Enter what you
   really sent from each.
3. Choose **Confirm dispatch**. Stock drops and the order's status changes.

If there isn't enough, nothing is sent and the page shows how much is short. You can then send what is available and keep the rest
outstanding. Held, recalled and out of date batches are always refused. A recorded dispatch can't be changed.

For goods that come back, open the dispatch and choose **Record a return**. They are withheld until a manager decides.

## Flag and recall a batch

1. **Anyone on the staff:** choose **Flag a batch**, find it, pick the location and say what is wrong. The batch is held everywhere at once.
2. **Manager:** a number appears beside **Recall cases** on every page. Open the case and choose **Decide**. Confirm the recall, or release the
   batch with evidence.
3. If a recall was a mistake, a manager opens the case and chooses **Reverse recall**. The original recall stays in the history.

**Pending attention** means the hold couldn't be recorded at some location. The batch is still blocked. Choose **Try the hold again**.

## Trace a batch

Find the batch by supplier, product or code and choose **Trace**. You see where it came from, what is left and where, every movement, and
who received it. Orders still waiting are listed apart from orders already supplied. Add notes as you make calls.

To go the other way, open an order that has been dispatched and choose **Trace back**. It lists each batch sent, its supplier and its deliveries.

If records are missing, the page says so. Don't treat an incomplete trace as proof that nobody received the batch.

## Reports

**Recall report:** choose **Generate recall report** on the trace or recall case. Check it, choose **Confirm report**, then **Export PDF**. If records
changed since it was generated, the app asks for a new one.

**Other reports:** choose **Reports**. There is one for every part of the app. Set the filters, then **Export CSV** or **Export Excel**. Codes such as
`00742` keep their zeros.

**Saved reports:** set the filters, choose **Save report** and name it. It opens with current records each time. You can share it with
everyone who may open that kind of report.

If an export fails, the app says so and nothing is downloaded. Try again from the same page.

## Users and history

- Administrators add people under **Users**, with a role and locations. New users choose their own password when they first log in.
- Managers and administrators can let someone else edit records from that person's page.
- **System history** shows who changed what, with old and new values. A manager limited to one location sees that location. Nobody can edit it.
- **Refused requests**, under Reports, lists every refused action.
- Deleting a recall report or note moves it to the **Archive**, where administrators and auditors can still open it.

## Try a whole recall with the demo data

Log in as each person in turn, or use separate browser profiles.

1. As `warehouse`, choose **Flag a batch**, search `00742` and choose **Flag**. Pick the location, say what is wrong and submit.
2. As `dispatch`, open the Palm Court order for Frozen Chicken. It says **Needs reallocation**, and the dispatch page won't send the batch.
3. As `manager`, open **Recall cases**, then the case, then **Decide**. Confirm the recall.
4. As `recall`, find `00742` in the search box, open the batch and choose **Trace**. Add a note.
5. Choose **Generate recall report**, check it, then **Confirm report** and **Export PDF**.
6. As `dispatch`, choose **Reallocate stock** on the order. It takes safe stock if there is any.
