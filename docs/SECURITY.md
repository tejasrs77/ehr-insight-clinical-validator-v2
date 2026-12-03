# Security model

| Operation | Admin | Clinician | Auditor |
| --- | --- | --- | --- |
| Assigned charts, documents, chat, validation, review and timeline | Granted charts | Granted charts | — |
| Create own chart | Yes | Yes | — |
| Provision users and grant access to an assigned chart | Yes | — | — |
| Read audit metadata and synthetic evaluation | Yes | — | Yes |
| Read basic runtime configuration | Yes | Yes | Yes |

Passwords use Argon2id. Access tokens expire after ten minutes and require an active server-side session. The HTTP-only, same-site refresh cookie rotates on use. Replay revokes the login session. The browser keeps access tokens in memory. Restricted mode requires HTTPS cookies and an explicit signing secret. Logins and expensive operations are rate-limited per API process.

Patient access is checked before object reads, search or workflow execution. Legacy search also requires an operator-provisioned mapping from the chart to the subject ID. SQL queries bind parameters and database constraints couple clinical children to their chart. Uploaded text is rendered as inert text, size and format are bounded, and the primary API stores only parsed contents. Audit and operational logs omit content. Run Uvicorn with access logging disabled to avoid chart IDs in request paths. External model tracing is disabled around the clinical graph. OpenAI egress in the authenticated path requires exact server-owned demo question and quote text. The payload contains only that text. Arbitrary uploads, legacy records and restricted charts are ineligible.

The inherited CSV is excluded from container builds and public demos. Confirm dataset permissions independently before use. A historical deployment example included a hardcoded password. Review and rotate any account that used it.

This prototype requires operational controls before handling sensitive records, including verified data rights, encryption at rest, access revocation procedures, logging retention, ingress limits and isolated document processing. There is no PHI de-identification guarantee. OCR offsets and boxes refer to extracted or processed sources.
