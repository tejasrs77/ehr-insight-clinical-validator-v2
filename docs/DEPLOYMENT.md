# Deployment

## Local containers

Install Docker with Compose and a working engine. Set `EHR_DB_PASSWORD` to a randomly generated value in the ignored `.env` or the shell environment. If the PostgreSQL volume already exists, use the value that initialized it. Compose mounts the value as a secret in the two services that need it. Run the stack from the repository root.

```sh
docker compose up --build -d
docker compose ps
docker compose exec backend python -m scripts.seed_platform
```

Open `http://127.0.0.1:8081` and sign in as `demo-admin` using the password you set. Swagger is `http://127.0.0.1:8000/docs`. PostgreSQL stays on the compose network. The Docker build excludes the inherited dataset and local databases. Compose uses demo mode, including a per-process development signing key.

Set `EHR_FRONTEND_PORT` in the ignored `.env` to change the host port.
The container still listens on 8080, and Compose derives its allowed browser
origins from the host port. The native PostgreSQL process can keep port 5432
because the service does not publish its database port to the host.

To use an installed local Ollama model in this synthetic Compose demo, set
`EHR_OLLAMA_MODEL=smollm2:135m`. The backend uses
`host.docker.internal` and `EHR_OLLAMA_PORT` (11434 by default).
Verify reachability from the backend container without sending a chart:

```sh
docker compose exec backend python -c "from urllib.request import urlopen; print(urlopen('http://host.docker.internal:11434/api/version', timeout=3).status)"
```

For the Docker browser checks, set `EHR_E2E_COMPOSE=1` and
`EHR_E2E_PASSWORD` to the synthetic admin's password in the Playwright
shell. Mirror the frontend port in `EHR_FRONTEND_PORT` there when overriding it.
Run `npm run e2e` from `frontend`.

Inside a terminal with Docker engine access, check the actual pgvector service
and schema with:

```sh
docker compose ps
docker compose exec postgres psql -U ehr -d ehr -c "SELECT extname, extversion FROM pg_extension WHERE extname = 'vector';"
docker compose exec postgres psql -U ehr -d ehr -c "SELECT version_num FROM alembic_version;"
docker compose exec postgres psql -U ehr -d ehr -c "SELECT format_type(atttypid, atttypmod) FROM pg_attribute WHERE attrelid = 'ehr_chunks'::regclass AND attname = 'embedding';"
docker compose exec postgres psql -U ehr -d ehr -c "SELECT indexname FROM pg_indexes WHERE tablename = 'ehr_chunks';"
```

## AWS design

Put the frontend and API behind an HTTPS Application Load Balancer with the same origin, for example ECS services in private subnets or isolated EC2 instances. Use RDS PostgreSQL with the vector extension, encrypted storage and application-specific credentials. Run migrations with a separate role. Store signing keys in Secrets Manager and use IAM task roles. Ingress should allow database access from the API security group only. Set `EHR_MODE=restricted`, `EHR_SECURE_COOKIE=true`, an explicit `EHR_JWT_SECRET`, and the HTTPS origin. Terminate TLS at the load balancer and configure trusted proxy headers for that network. Set ingress body/rate limits and container CPU, memory and request limits.

Use CloudWatch for content-free operational events. If retaining originals is required, place them in private encrypted S3 with retention policies and authorization checks. External providers and unrestricted runtime egress require separate review. The repository does not include deployed AWS resources or infrastructure-as-code.

## Public synthetic demo

Use the free Render web-service definition in the root Render blueprint and build from the repository root. The dedicated Dockerfile serves the React build and FastAPI under one HTTPS origin. The runtime migrates and seeds a fresh SQLite database, sets secure session cookies, and exposes readiness at /ready. Recruiters can open the demo without an administrator account. The server accepts only preset synthetic questions and serves recorded validation and review examples. The local Docker Compose setup retains PostgreSQL, pgvector, document ingestion, Ollama, and interactive reviews.
