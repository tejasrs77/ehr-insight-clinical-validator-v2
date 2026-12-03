# Testing

From the repository root, with the virtual environment active:

```sh
python -m pytest --cov=src.platform_v2 --cov-report=term-missing
python -m pip check
ruff check src/platform_v2 src/api/main.py src/ui/app.py migrations tests evaluation
python -m scripts.run_evaluation
```

The PostgreSQL test requires `EHR_TEST_POSTGRES_URL` pointing at a disposable PostgreSQL database with pgvector support. OCR tests require Tesseract. SQLite coverage does not establish PostgreSQL integration.

From `frontend`, run `npm ci`, `npm test`, `npm run lint`, `npm run check` and `npm run build`. For Playwright, start the API and Vite, seed a demo administrator, set `EHR_E2E_PASSWORD` to its ephemeral password and optionally `EHR_E2E_BROWSER=chrome` for an installed Chrome. With Playwright's default browser, run `npx playwright install chromium`. Execute `npm run e2e` from `frontend`. Run these tests with a disposable synthetic database because the browser test creates a chart and review record.


The host verification script in the README covers the Compose smoke checks and
runs `tests/test_postgres.py` against a temporary container. It does not pass the
Compose demo database to pytest. The isolated release suite generates PDF,
DOCX, JSON, JPEG and scanned PDF fixtures in memory. The LangGraph timeout test
runs the real graph with a deliberately slow retrieval step and checks that
the timed-out request leaves no workflow and can reuse its request key.
Synchronous work already running may finish during executor cleanup.
