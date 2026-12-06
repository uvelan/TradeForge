# Manual chart lock

* AUDUSD 4f242f7001569256d0fa. From the 1790067240 decision to 05:00 NY the lowest executable ask was 71100. Entry 71080, stop 71050, target 71160 (even ±1) therefore never fills. Expect no operator fill marker and no realized R. The mechanical entry 71124 fills on row 83035 at 1790067358838; that marker belongs only to the mechanical comparison. Original reopened decision is 04:54 NY / 14:24 India.
* GBPUSD 4697798064b568e4d124. For the exact 134540 / 134475 / 134580 plan the long fills on ask 134540 at row 19557, 1780472411727. Target bid first reaches 134581 on row 19751, 1780472600394. Book target 134580 and +40/65 R. If mouse raster saves entry 134539, row 19560 at 1780472415149 first qualifies. If it saves 134541, row 19557 still qualifies. Recompute realized R at exact saved levels. The mechanical trade fills later at row 21490, 1780474057673, and exits at session end. Original decision is 03:39 NY / 13:09 India.

For both, assert exact persisted prices after quantized input, journal reopen and timeframe switch. Before fill time there is no fill marker; after it only the filled control has an operator marker.
