# TRUTHSCAN

India-first live news, current-rumour discovery, attributed fact-checking, and evidence-based verification built with FastAPI, SQLite, and a responsive editorial frontend.

## Current capabilities

- Live hybrid news retrieval from publisher RSS and Google News discovery.
- Latest-rumour desk restricted to a rolling 14-day publication window.
- Five-source external fact-check policy: an attributed false-or-misleading verdict requires closely matching negative findings from at least five distinct named fact-check organizations. A single feed review remains **More Verification Needed**. Every review names and links its external publisher; TRUTHSCAN does not employ field reporters.
- In-app fact-check reading from every current rumour card, followed by the original publisher link for complete context.
- In-app evidence reports with current reporting, named publishers, fact-check ratings, corrections, and important reader information.
- Unified text, URL, public social-link, screenshot, and direct-video verification. Screenshot OCR uses memory-efficient local PaddleOCR with Gemini Vision fallback. Uploaded videos and publicly exposed social videos use Gemini audio/frame understanding; the main extracted claim is compared with publishers and fact-check sources, while additional claims get separate follow-up actions. Public X text uses official oEmbed without requiring a bearer token, public Facebook/Instagram links can use live yt-dlp extraction when Graph access is unavailable, and Reddit public JSON supplies post text plus exposed Reddit-hosted image/video analysis.
- Current Reddit desk spanning `r/IsItBullshit`, `r/DebunkThis`, `r/factcheck`, `r/india`, `r/IndiaNews`, `r/news`, and `r/worldnews`. Optional Reddit app credentials enable official OAuth `/new` listings; without them, every fallback card is honestly labelled as current Google-indexed Reddit discovery. Fetching or opening a card never verifies it automatically—the reader chooses **Compare & Verify**, which compares the main claim with connected fact-check sources and current named-publisher reporting.
- Secure editorial account page with accessible sign-up/sign-in tabs, password visibility and strength guidance, inline validation, PBKDF2 password hashes, HttpOnly sessions, email verification, password reset, OAuth scaffolding, and persistent rate limits. Social-login controls appear only when their provider is configured.
- Optional Gemini, X, Meta, Reddit OAuth, YouTube, Google Fact Check, GNews, and NewsAPI integrations.

No confidence percentage is presented as a probability of truth. Missing coverage is not treated as proof that a claim is fake.

## Repository layout

```text
truthscan/
├── Dockerfile                 # Production image with PaddleOCR plus Tesseract fallback
├── index.html                 # Single-page frontend shell
├── app.js                     # Frontend application and API integration
├── styles.css                 # Editorial responsive design
├── data.js                    # Clearly labelled offline/demo fallback items
├── backend/
│   ├── app/                   # FastAPI application and services
│   ├── requirements.txt       # Python dependencies
│   ├── .env.example           # Safe backend configuration template
│   └── README.md              # Detailed API and architecture documentation
├── API_KEY_SETUP/
│   ├── 1_PUT_KEYS_HERE.env.example
│   ├── 2_INSTALL_KEYS.sh
│   └── README.md
└── docs/
    └── GITHUB_WINDOWS.md      # Windows 11 GitHub instructions
```

Runtime secrets, the SQLite database, caches, and virtual environments are deliberately excluded from Git.

## Run locally on Windows 11

Open PowerShell in the repository folder:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r backend\requirements.txt
Copy-Item backend\.env.example backend\.env
uvicorn backend.app.main:app --host 0.0.0.0 --port 8000
```

Open `http://localhost:8000`.

If PowerShell blocks activation, either use Command Prompt with `.venv\Scripts\activate.bat`, or run the virtual-environment executables directly.

## Credentials

Do not commit real credentials. For local setup:

```powershell
Copy-Item API_KEY_SETUP\1_PUT_KEYS_HERE.env.example API_KEY_SETUP\1_PUT_KEYS_HERE.env
```

Fill the copied file locally. See [`API_KEY_SETUP/README.md`](API_KEY_SETUP/README.md). Production credentials belong in the hosting provider's encrypted environment/secrets settings.

## Documentation

- [External fact-check transparency policy](docs/FACT_CHECK_TRANSPARENCY.md)
- [Windows 11 GitHub workflow](docs/GITHUB_WINDOWS.md)
- [Stable Render deployment](docs/RENDER_DEPLOY.md)
- [Backend API and architecture](backend/README.md)
- [Credential setup](API_KEY_SETUP/README.md)

## Release validation

Before pushing or deploying, run:

```bash
bash scripts/validate_release.sh
```

It runs the complete backend test suite, Python and JavaScript syntax checks, shell checks, and the local Render Blueprint structure check. The included GitHub Actions workflow repeats that validation and then builds the production Docker image.

## Deployment note

A local signed-in account and browser cookie are development data. They are deliberately excluded from the GitHub-ready ZIP and do not transfer to production. The deployed persistent database starts with no users; each reader signs up there, verifies the email delivered by the configured SMTP provider, and can then sign in on future visits.

GitHub stores the source code but GitHub Pages cannot run this complete application because it needs FastAPI, persistent storage, background-capable verification, native OCR/media dependencies, SMTP, and backend-only provider credentials. The included Dockerfile and validated `render.yaml` make Render the supported deployment path; see [`docs/RENDER_DEPLOY.md`](docs/RENDER_DEPLOY.md). Vercel would require a separate stateless architecture with external storage, a database, and media workers.
