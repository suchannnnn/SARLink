# SARLink load-test - 2026-11-02 16:42:14  (example: single-machine development run)

API: `http://127.0.0.1:8000`

| Result | Test | Detail |
|---|---|---|
| PASS | NODE-03: rows stored = rows sent | sent 150, stored 150 |
| PASS | NODE-04: rows stored = rows sent | sent 150, stored 150 |
| PASS | NODE-05: rows stored = rows sent | sent 150, stored 150 |
| PASS | NODE-06: rows stored = rows sent | sent 150, stored 150 |
| PASS | NODE-07: rows stored = rows sent | sent 150, stored 150 |
| PASS | NODE-08: rows stored = rows sent | sent 150, stored 150 |
| PASS | NODE-09: rows stored = rows sent | sent 150, stored 150 |
| PASS | NODE-10: rows stored = rows sent | sent 150, stored 150 |
| PASS | No duplicates created under load | duplicates 0 -> 0 |
| PASS | No invalid messages under load | invalid 0 -> 0 |
| PASS | Throughput | 1200 messages from 8 concurrent nodes in 8.0s (~149 msg/s) |

**11/11 passed**