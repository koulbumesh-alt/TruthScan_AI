# Deploy TRUTHSCAN on Render

Render is the supported production target for this repository. TRUTHSCAN is a stateful FastAPI application with SQLite accounts, background-capable verification jobs, a Docker OCR runtime, and uploads up to 50 MB. Keep the frontend and API in the same Render web service.

## What the Blueprint creates

The root `render.yaml` creates:

- one Docker web service;
- one 1 GB persistent disk mounted at `/var/data`;
- a single 1 CPU / 2 GB instance (`plan: 1c-2g`);
- an automatically generated admin key;
- a lightweight deployment health check at `/api/v1/ready`;
- SQLite storage at `/var/data/truthscan.db`.

The service intentionally runs one Uvicorn worker because the attached SQLite database and in-process verification-job registry are single-instance components.

Render automatically supplies `RENDER_EXTERNAL_URL`. TRUTHSCAN uses it for account links and OAuth callbacks when `TRUTHSCAN_APP_BASE_URL` is not set, so the Blueprint does not hardcode a possibly incorrect service hostname.

## Deploy from GitHub

1. Extract the GitHub-ready ZIP and push its `truthscan` folder to a GitHub repository.
2. Sign in to Render and choose **New → Blueprint**.
3. Connect the repository containing `render.yaml` at its root.
4. Review the paid web-service and 1 GB disk settings, then apply the Blueprint.
5. Wait for `/api/v1/ready` to return HTTP 200.
6. Open `/api/v1/health` for the detailed database, provider, OCR, and version report.

The Docker container binds to `0.0.0.0:$PORT`, installs FFmpeg and multilingual Tesseract, installs the Python dependencies, attempts to preload the mobile PaddleOCR models, compiles the backend, and imports the FastAPI app during the image build. If Paddle model preloading is temporarily unavailable, the build continues with Tesseract and optional Gemini OCR fallbacks rather than failing the entire deployment.

## Persistence and instance size

Do not remove the disk from a real deployment. Accounts, sessions, authentication-rate-limit records, and cached articles are stored in SQLite. Render's ordinary container filesystem is ephemeral.

The Blueprint uses 2 GB RAM for the OCR and media stack. A smaller instance can run ordinary news and text verification, but local PaddleOCR or media processing can exceed a small memory allowance. If you deliberately create a temporary free demo, remove the `disk` block, change the plan to `free`, and accept that all database state can disappear after a restart or redeploy.

A persistent Render disk can attach to only one running instance. Do not increase `numInstances` while SQLite is in use. Migrate the repository boundary to PostgreSQL before horizontal scaling.

## User-login email settings required at first deployment

The Blueprint prompts for these values so public users can complete email verification and password recovery:

```text
SMTP_HOST
SMTP_USERNAME
SMTP_PASSWORD
SMTP_FROM_EMAIL
```

Use an SMTP credential from your transactional-email provider and enter it only in Render's encrypted Environment screen. `SMTP_PORT=587` and `SMTP_USE_TLS=true` are supplied by the Blueprint and can be changed when a provider requires different settings.

Password signup and sign-in are implemented independently, but an unverified public account cannot receive its ownership-verification or recovery link without SMTP. Local development intentionally shows one-time links instead; production never exposes those links in an API response.

## Optional provider secrets

Add only the integrations you use in **Render → Service → Environment**. Never commit their values:

```text
GEMINI_API_KEY
YOUTUBE_API_KEY
GOOGLE_FACT_CHECK_API_KEY
X_BEARER_TOKEN
META_ACCESS_TOKEN
META_INSTAGRAM_ACCOUNT_ID
REDDIT_CLIENT_ID
REDDIT_CLIENT_SECRET
REDDIT_USER_AGENT
GNEWS_API_KEY
NEWSAPI_KEY
GOOGLE_OAUTH_CLIENT_ID
GOOGLE_OAUTH_CLIENT_SECRET
META_OAUTH_APP_ID
META_OAUTH_APP_SECRET
```

If you add a custom domain, set these to that exact HTTPS origin and redeploy:

```text
TRUTHSCAN_APP_BASE_URL=https://truthscan.example
TRUTHSCAN_CORS_ORIGINS=https://truthscan.example
```

For the default `*.onrender.com` address, leave both unset so TRUTHSCAN uses Render's automatically assigned URL.

Production mode suppresses development-only verification and password-reset links. Confirm that the account page reports **Email Verification Ready** before inviting users.

## OAuth callbacks

After the final public origin is known, register these exact callbacks:

```text
https://YOUR-FINAL-HOST/api/v1/auth/oauth/google/callback
https://YOUR-FINAL-HOST/api/v1/auth/oauth/meta/callback
```

## Post-deploy checks

Run these against the final HTTPS origin:

```bash
curl -fsS https://YOUR-FINAL-HOST/api/v1/ready
curl -fsS https://YOUR-FINAL-HOST/api/v1/health
curl -fsS 'https://YOUR-FINAL-HOST/api/v1/reddit/posts?limit=3'
curl -fsSI https://YOUR-FINAL-HOST/
```

Confirm:

- readiness returns `status: ready` and the current version;
- detailed health returns `status: ok` and `database: connected`;
- the home page and versioned JS/CSS assets return HTTP 200;
- the Reddit endpoint returns either official OAuth posts or the labelled indexed fallback;
- the account page reports **Email Verification Ready**;
- a test user can sign up, receive the email, verify once, sign out, and sign back in;
- password recovery emails arrive and resetting a password revokes the old session;
- text verification and a small screenshot work;
- the disk remains mounted and the account still exists after a manual redeploy.

## Why this ZIP does not target Vercel

The current application accepts image uploads up to 10 MB and video uploads up to 50 MB, uses a persistent SQLite database, packages native OCR/media dependencies, and can run longer verification jobs. Those requirements do not fit a default stateless function deployment cleanly. A future Vercel architecture would require external PostgreSQL, direct-to-object-storage uploads, a worker/queue for media analysis, and separate frontend/API deployment logic. Render's Docker web-service model is therefore the supported no-rearchitecture deployment path.
