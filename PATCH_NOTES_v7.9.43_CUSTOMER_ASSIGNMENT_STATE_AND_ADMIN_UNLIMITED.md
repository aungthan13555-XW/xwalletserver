# X-WALLET v7.9.43 — Customer Assignment State & Admin Assignment Access

Based strictly on the uploaded v7.9.42 backup.

## Scoped changes
- Customer rows with an active assignment now show a visible green `✓ ASSIGNED` state and the current assigned employee remains visible.
- The row's existing bulk-selection checkbox remains separate from the assignment-state indicator, so bulk assign/unassign selection behavior is preserved.
- The current assigned employee is preselected in the assignment selector.
- Super Admins and Admins can access customer assignment/recovery controls without a customer-assignment quota or a per-admin `customers.assign` toggle.
- A narrowly scoped employee-picker endpoint exposes only active employee account identifiers and labels for this workflow.
- Single and bulk assignment operations prevent duplicate active assignments. Repeating an assignment to the same employee is idempotent; assigning an already-owned customer to a different employee requires unassigning it first.
- Bulk assignment no longer has the previous arbitrary 500-customer cap.
- Customer state refreshes after an individual assignment or recovery.
- Assignment/recovery does not delete messages, tags, assignment history, or customer records.

## Files changed
- `app/main.py`
- `static/index.html`

No database schema migration was added.
