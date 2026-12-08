# VeriRAG

VeriRAG answers questions about searchable PDFs and shows the passages used to support its answers. The Next.js workspace includes a fictional leave-policy demo that runs without a database or AI credentials.

[Open VeriRAG](https://evaluated-rag-assistant.vercel.app)

## Local development

Use Node.js 22 and Python 3.12. The backend requires PostgreSQL with pgvector. A Gemini API key enables hybrid retrieval, generated answers, and claim evaluation.

1. Copy `backend/.env.example` to `backend/.env`. Set `DATABASE_URL` and add `GEMINI_API_KEY` for AI features. For Supabase, use the PostgreSQL connection string from **Connect**. The session pooler works on IPv4-only networks. A persistent backend can also use a direct IPv6 connection. [Supabase connection guide](https://supabase.com/docs/guides/database/connecting-to-postgres)
2. Run the [initial schema](backend/migrations/001_verirag.sql) and [keyword fallback migration](backend/migrations/002_keyword_fallback.sql) in that order as the database owner. In Supabase, run the files in the SQL Editor. With local PostgreSQL, run `psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/001_verirag.sql -f backend/migrations/002_keyword_fallback.sql` from the repository root with `DATABASE_URL` exported.
3. Install and start the API from `backend`.

   ```sh
   python -m venv .venv
   # Activate .venv for your shell, then run:
   python -m pip install -r requirements.txt
   python -m uvicorn app.main:app --reload
   ```

4. Copy `frontend/.env.example` to `frontend/.env.local`. From `frontend`, run `npm ci` and `npm run dev`, then open [localhost:3000](http://localhost:3000). Use a synthetic or public PDF first.
5. Check [API readiness](http://127.0.0.1:8000/health) and [OpenAPI docs](http://127.0.0.1:8000/docs). Run `npm run lint` and `npm run build` from `frontend`.

## Production deployment

| Component | Configuration |
| --- | --- |
| Supabase PostgreSQL | Render applies pending migrations at API startup using its existing database connection. Set `AUTO_MIGRATE=false` and apply the migrations separately if your runtime database role is restricted. |
| Render API | Git root directory `backend`. Use Python 3.12. Build command `pip install -r requirements.txt`. Start command `uvicorn app.main:app --host 0.0.0.0 --port "$PORT"`. Health check path `/health`. Set `DATABASE_URL`, `GEMINI_API_KEY`, and `FRONTEND_URL` in Render. Enter frontend origins as comma-separated URLs. |
| Vercel frontend | Git root directory `frontend`, production branch `main`, framework Next.js. Set `NEXT_PUBLIC_API_URL` to the HTTPS Render service origin. Redeploy when changing this build-time value. |

Keep `DATABASE_URL` and `GEMINI_API_KEY` on Render. The default `GEMINI_MODELS` value is `gemini-3.5-flash-lite,gemini-3.1-flash-lite`. Apply the same value if an older Render environment override is present.

Verify that the Render health check returns HTTP 200 and database status `ready`. Then open the Vercel site, try a sample question, upload a non-sensitive searchable PDF, ask a question with a known answer, check the cited page, and delete the test document. Check that a second browser profile starts with an empty personal library.

### AI release verification

1. Use a backend service in a [Gemini-supported region](https://aistudio.google.com/docs/available-regions). The current Render service has returned `LOCATION_UNSUPPORTED`. Verify a replacement service before switching Vercel. Render requires a new service to change regions. [Render regions](https://render.com/docs/regions)
2. Point the replacement service at the existing PostgreSQL database to preserve documents and workspaces. Run or verify the migrations, then confirm `/health` returns `database: "ready"` and upload preflight succeeds from the production Vercel origin.
3. Upload a synthetic PDF. Require `index_mode: "hybrid"` from the upload response. Ask a question with a known answer, check the source quote and page, and require both `gen:` and `eval:` in `metrics.model_used`. Ask a question whose answer is absent and confirm that no faithfulness score is displayed. Delete the fixture and confirm the library is clear. The health endpoint checks database readiness independently of Gemini.
4. Set Vercel's production `NEXT_PUBLIC_API_URL` to the verified backend origin and redeploy. Re-run the browser checks on mobile and desktop, including the demo with the API blocked. Existing keyword-indexed PDFs need to be uploaded again to generate embeddings.

### Automated checks

- Run `npm run lint` and `npm run build` from `frontend`.
- Run `python -m unittest discover -s tests -v` from `backend` with a **disposable** PostgreSQL database that has pgvector available. Integration tests apply migrations and create/remove synthetic documents.
- With that database still available and Python 3.12 on your path, run `npx playwright install chromium` and `npm run test:e2e` from `frontend`. Playwright starts the app and API locally. These browser tests exercise the real keyword fallback with Gemini disabled. Backend integration tests exercise the AI contract with deterministic model responses.

For the existing public deployment, set these production values:

```dotenv
# Vercel
NEXT_PUBLIC_API_URL=https://verirag-api-ivey.onrender.com

# Render
FRONTEND_URL=https://evaluated-rag-assistant.vercel.app
```

Redeploy Vercel after changing its public URL setting. The browser checks `GET /health` and then `GET /api/v1/documents` before enabling uploads. The connection flow retries transient failures using three attempt budgets of 15, 25, and 45 seconds, with 2- and 5-second pauses. Uploads have a separate 120-second timeout and require manual retry to avoid duplicate indexing. On a [Render Free instance](https://render.com/docs/free#spinning-down-on-idle), allow time for the first request after an idle period to wake up the API.

## How it works

- PyMuPDF extracts selectable text and creates overlapping passages with page numbers. The API accepts PDFs up to 15 MB, 120 pages, and 400 passages. Image-only and password-protected files require conversion first.
- Gemini `gemini-embedding-001` produces normalized 768-dimensional vectors. PostgreSQL combines cosine similarity and English full-text search using reciprocal rank fusion. Reindex existing documents before switching embedding models.
- Gemini returns a structured answer and proposed citations. The server accepts citation quotes that match the cited retrieved passage. A second model call evaluates factual claims against the retrieved text and reports the share it judged supported.
- When Gemini cannot create embeddings, VeriRAG indexes selectable PDF text for keyword search. Keyword results show verbatim excerpts with page numbers. A whole-document request such as `summarize` shows excerpts from up to three indexed pages in this mode. Re-upload keyword-indexed PDFs after Gemini is restored to enable hybrid retrieval for them.
- A random browser-local workspace key scopes uploads, queries, and deletion. PostgreSQL stores a hash of the key, document metadata, text passages, and embeddings. Clearing browser storage removes access to that browser's documents. Delete unused documents from the library. Content and questions are sent to Gemini for processing.
- Rows created before the workspace migration are retained. They have no workspace owner until the database administrator explicitly assigns one or the owner uploads the PDF again. Direct browser roles are denied access to the database tables and search functions.
