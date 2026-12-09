# HRMS side: what was built and how to switch it on

The Connector talks to the HRMS through the API in `api-contract.md`. That API, the HR screens and the
database tables now exist as a branch of the HRMS repo (`feature/face-attendance`). Nothing is live until that
branch is merged and deployed.

## What the branch adds to the HRMS
| Part | Where |
|---|---|
| Tables `FaceSetupKey`, `FaceConnector`, `FaceCamera`, `FaceTemplate`, `FaceConsent`, `FaceEvent` | `prisma/schema.prisma` (new tables only, no existing table changed) |
| Connector API: pair, heartbeat, cameras, templates, events | `src/app/api/attendance/connectors/*`, `.../templates`, `.../events` |
| HR API: setup keys, connectors, cameras, enrollment, consent withdrawal, live log | `src/app/api/face/*` |
| HR screen (Connectors & cameras, Employees, Live log) | `src/app/face-attendance/page.tsx`, link in the sidebar |
| Shared logic | `src/lib/face/*` |

Recognition events become normal `RawAttendancePunch` rows (`deviceType = FACE`, IN = `CHECK_IN`, OUT =
`CHECK_OUT`), so shifts, lateness, regularisation and payroll use them without any change.

## Switching it on
1. Merge the branch and run `prisma db push` (or your usual migration) to create the six tables.
2. Start the template service next to the HRMS (it needs the two model files, see `scripts/download_models.py`):
   `FACE_TEMPLATE_SERVICE_KEY=<long secret> python -m template_service.server --port 8099`
   or build `template_service/Dockerfile`.
3. Give the HRMS two environment variables: `FACE_TEMPLATE_SERVICE_URL` (for example `http://localhost:8099`)
   and the same `FACE_TEMPLATE_SERVICE_KEY`.
4. In the HRMS open **Face Attendance**:
   - *Employees*: pick an employee, add 2 to 8 photos, tick consent, Enroll.
   - *Connectors & cameras*: Create setup key, then enter the company code (the company's slug) and the key in the
     Connector's Connect tab.

## Behaviour worth knowing
- The company code a Connector uses is the tenant `slug`; `employee_id` in the API is the employee code.
- Photos are converted in memory and discarded; only templates are stored. No consent means no template, and
  events for an employee without consent are rejected (`no_consent`).
- Withdrawing consent deletes the template on the server and on every Connector at its next sync (5 minutes).
  An employee who leaves (`EXITED`/`ARCHIVED`) is removed the same way at the next sync.
- Revoking a connector in the HRMS makes its next call fail with 401; the PC then wipes its templates.
- The 60 requests/minute limit is counted in server memory. With several server instances each one counts
  separately; use a shared store (Redis) if that matters.
- Not built: company-level Connector settings screen (values can be put in `Tenant.settings` under
  `faceAttendance`, see `src/lib/face/settings.ts`), snapshot storage (snapshots are accepted and discarded),
  and automated tests against a real database.
