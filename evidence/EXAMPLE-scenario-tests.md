# SARLink scenario-tests - 2026-11-02 16:31:58  (example: single-machine development run)

API: `http://127.0.0.1:8000`

| Result | Test | Detail |
|---|---|---|
| PASS | Duplicate message (same messageId twice) | NODE-03-T1793608309 stored 1 time(s) |
| PASS | Out-of-order message | history keeps both: True; older one appliedToState=false: True |
| PASS | Invalid messages rejected and logged | dead-letter count 0 -> 3 |
| PASS | Payload nodeId must match topic | spoofed nodeId rejected |
| PASS | Broker ACL: node cannot write another node's topic | message on NODE-04's topic was dropped by the broker |
| PASS | Broker refuses anonymous client | reason code: Not authorized |
| PASS | Broker refuses wrong password | reason code: Not authorized |
| PASS | No token -> 401 | GET /api/v1/nodes without token: 401 |
| PASS | Valid role -> 200 | GET /api/v1/nodes as operator: 200 |
| PASS | Wrong role/owner -> 403 | operator PATCH OP-001 (created by admin): 403 (expect 403 when run as an Operator) |
| PASS | Login rate limit | status codes: [401, 401, 401, 401, 401, 401, 401, 401, 401, 429, 429, 429] |

**11/11 passed**