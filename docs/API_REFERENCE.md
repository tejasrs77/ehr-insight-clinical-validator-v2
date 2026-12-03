# HTTP API

Swagger is at `/docs`. Patient routes use the `/api/v1` prefix and a bearer token. Login returns an access token and sets a scoped refresh cookie. Refresh rotates the cookie. Logout revokes the active session.

| Method | Endpoint | Operation |
| --- | --- | --- |
| GET | `/health`, `/ready` | Process and migration readiness |
| POST | `/auth/login`, `/auth/refresh`, `/auth/logout` | Session lifecycle |
| GET, POST | `/patients` | List assigned charts or create a chart |
| GET | `/patients/{patient}` | Read authorized chart |
| POST | `/users` | Create user with a role |
| PUT | `/patients/{patient}/grants/{user}` | Grant chart access |
| GET, POST | `/patients/{patient}/documents` | List or upload using multipart field `file` |
| GET | `/patients/{patient}/documents/{document}` | View extracted sources |
| GET | `/patients/{patient}/documents/{document}/fhir` | Export a supported bundle |
| POST | `/chat`, `/clinical-query` | Answer from authorized chart evidence |
| GET | `/workflows` | List scoped reports, optionally with `pending_only=true` |
| POST | `/patients/{patient}/workflows` | Run validation with `document_id` and `request_key` |
| GET, POST | `/patients/{patient}/workflows/{run}`, `…/{run}/review` | Read or review a report |
| GET | `/patients/{patient}/timeline` | Filter with `kind`, `after`, and `before` |
| GET | `/me`, `/config`, `/audit`, `/evaluation` | User and operations information |

Validation errors contain field paths and types. Responses include a server-generated `X-Request-ID`. A missing patient grant and an unknown patient both produce 404 on patient routes.
