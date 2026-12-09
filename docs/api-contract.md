# Attendance API contract (Connector ⇄ HRMS)

This is what the Connector expects from the HRMS backend. It follows section 9 of the PRD
(`HRMS Face Recognition Attendance PRD v1.0`). `mock_server/server.py` implements it for development;
the real HRMS must behave the same way. All calls use HTTPS and `Authorization: Bearer <connector token>`
except pairing. **The company always comes from the token, never from the body.**

| Endpoint | Auth | Purpose |
|---|---|---|
| `POST /api/attendance/connectors/pair` | setup key | `{company_code, setup_key, pc_name, version}` → `{connector_id, token}`. Key is single-use, expires in 24 h. Wrong/used/expired → 403. |
| `POST /api/attendance/connectors/heartbeat` | token | Every minute. Request carries `version, model_version, cameras[{camera_id,status,fps,too_dark}], queue_size, cpu_percent, memory_percent, clock_offset_seconds, sent_at`. Response: `{server_time, settings{...}, cameras[{camera_id,name,direction}]}` — `settings` may override `cooldown_seconds`, `cross_camera_seconds`, `snapshots_enabled`, `match_threshold`, `match_margin`, …; `cameras` carries HR renames / direction changes. |
| `PUT /api/attendance/connectors/cameras` | token | `{cameras:[{camera_id,name,direction}]}`. No IPs, no passwords. |
| `GET /api/attendance/templates?since=<cursor>` | token | `{cursor, model_version, upserts:[{employee_id,name,templates:[base64 float32[128]]}], deletes:[employee_id]}`. Empty `since` = full list. |
| `POST /api/attendance/events` | token | `{connector_id, events:[…≤100]}` → `{results:[{event_id,status,reason?}]}` |

## Event
```json
{"event_id":"uuid (made on the PC)","employee_id":"EMP023","camera_id":"cam_main_door",
 "direction":"IN","occurred_at":"2026-12-02T09:40:12+05:30","confidence":0.94,
 "model_version":"sface-2021dec","snapshot":"<base64 JPEG ≤ 20 KB, optional>"}
```

## Server rules the Connector relies on
| Case | Server answers |
|---|---|
| New `event_id` | `saved` |
| `event_id` already stored | `duplicate` (Connector treats as success — makes retries safe) |
| Unknown employee / camera, or other company's | `rejected` + `unknown_employee` / `unknown_camera` (never reveal existence elsewhere) |
| Older than 7 days or > 5 min ahead | `rejected` + `bad_time` |
| Consent withdrawn | `rejected` + `no_consent` (discard snapshot) |
| Token revoked / invalid | **401 for the whole request** → Connector stops, wipes templates, shows "Disconnected by your admin" |
| Bad JSON / batch > 100 | 400, nothing saved |
| > 60 requests/min per connector | 429 with `Retry-After` |

The Connector removes an event from its offline queue only on `saved`, `duplicate` or a permanent
`rejected`. Anything else (network error, 5xx, 429) is retried with back-off 2 s → 5 min.

## Template compatibility (important)
Templates are SFace 128-float vectors (`model_version = "sface-2021dec"`, OpenCV Zoo
`face_recognition_sface_2021dec.onnx`). **The server must build templates with the same model and the same
alignment** (YuNet detection → `FaceRecognizerSF.alignCrop` → `feature`). The Connector refuses to apply
templates whose `model_version` differs from its own.

## Not yet in the real HRMS
Everything above, plus the nine tables, consent, enrollment and the HR screens (PRD sections 8 and 10), still
has to be built on the HRMS side. Existing tables to extend: `RawAttendancePunch`, `DailyAttendanceRecord`,
`ShiftPolicy`, `AttendanceRegularization`, `AuditLog`.
