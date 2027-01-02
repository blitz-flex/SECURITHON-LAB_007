# SECURITHON LAB // Enterprise Cyber-Range Architecture

![Securithon Lab Banner](./app/static/img/readme_banner.jpg)

Securithon Lab is a production-grade, asynchronous cyber-range emulation platform designed for automated threat simulation, live vulnerability analysis, and defensive code-level verification (AppSec). By deploying isolated containerized micro-architectures (sandboxes), the platform simulates realistic attack vectors, providing security engineers with an active environment to analyze system vulnerabilities, implement defensive patches, and execute automated regression audits.

---

## 🏛️ System Architecture & Data Flow

The platform relies on a highly decoupled, asynchronous, API-first architecture. It integrates non-blocking network I/O, container virtualization, and cryptographic session verification.

```mermaid
graph TD
    Client[Web Client: HTML5 / WS / Tailwind CSS] <--> |FastAPI ASGI Routing | AppCore[FastAPI Core Engine]
    AppCore <--> |SQLAlchemy ORM | DB[(SQLite / Session Cache)]
    AppCore <--> |Docker daemon API | Daemon[Docker Container Orchestrator]
    Daemon <--> TargetApp[Isolated Sandbox Targets]
    AppCore <--> |Dual-Factor Authentication | CryptEngine[Email OTP Verification]
    AppCore <--> |Structured Context Injection| GeminiAPI[Gemini LLM Security Mentor API]
```

### Architectural Subsystems
- **Asynchronous Execution Layer (FastAPI & Uvicorn)**: Handles high-concurrency client sessions, real-time logging, and WebSocket terminal streams without blocking main event loops.
- **Dynamic Virtualization Sandbox Orchestrator**: Directly interfaces with the Docker daemon API to provision, monitor, and tear down isolated target containers dynamically based on active scenarios.
- **Account security** uses versioned sessions and single-use email verification codes.
- **Context-Aware AI Mentorship Integrator**: Formulates and structures telemetry metadata from active challenge containers to provide real-time, sandbox-specific AI guidance via the Gemini API.

---

## 📂 Structural Codebase Organization

```
SECURITHON-LAB_007/
├── app/
│   ├── api/v1/          # RESTful endpoints (Auth, System, Sandbox, Terminals)
│   ├── core/            # Security middleware, JWT codecs, and environment configurations
│   ├── crud/            # Database abstraction and CRUD transactions
│   ├── db/              # SQLAlchemy session pools and schema migrations
│   ├── middleware/      # CSRF validation and response header security policy enforcement
│   ├── models/          # SQLAlchemy relational database schemas
│   ├── schemas/         # Pydantic data validation and serialization schemas
│   ├── services/        # Docker validation logic and AI mentor context managers
│   ├── static/          # CSS assets, JS modules, and client-side terminal logic
│   └── templates/       # Modular Jinja2 layout files and glassmorphic components
└── docker_files/        # Blueprints and Dockerfiles for target sandboxes
```

## Quick Start

Use Python 3.14. Configure a private, stable random `SECRET_KEY` in your environment or local `.env` before starting.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -c "import secrets; print(secrets.token_urlsafe(48))"
# Save the generated value as SECRET_KEY before starting the app.
python run.py
```

Open http://127.0.0.1:8000. To run with Docker, use `docker compose up --build`.

The container runs as the unprivileged user 10001 and can write only to `/app/data` and `/app/catalogs`. Compose hands an `app-data` volume from an earlier version over to that user. If you mount a host folder at `/app/data` instead, run `chown -R 10001:10001` on it once.

## Runtime configuration

- Compose stores SQLite in the `app-data` volume. Set `DATABASE_URL` to use an existing database. Back up the database before the first startup, which adds missing columns. Set `DEV_MODE=true` only for local HTTP development. It also turns on the API description at `/docs`, which is off everywhere else.
- The browser session lives only in a `Secure`, HttpOnly cookie, so serve the site over HTTPS. Over plain HTTP sign-in works only with `DEV_MODE=true` or `COOKIE_SECURE=false`. API clients can still send the token as a `Bearer` header.
- Pages send a Content Security Policy that runs only the site's own scripts. Give inline scripts `nonce="{{ csp_nonce }}"`, use `data-action` with `utils/actions.js` instead of `onclick`, and pin CDN files to an exact version with an `integrity` hash.
- Sign-in attempts are limited per address, and per username from one address (the admin setting "Sign-in attempts", five minute windows). Behind a reverse proxy, set `FORWARDED_ALLOW_IPS` to the proxy's addresses so Uvicorn sees the client address; otherwise all users share the proxy's limit.
- Administrators are signed out after being idle for the minutes set in "Idle administrator" (30 by default).
- Admin platform settings (maintenance mode, announcement, registration, login limit, session timeout) are stored in the database. On startup the app removes lab containers and networks left by an earlier run. It keeps them while another instance on the same machine is using the lab daemon; instances on different machines cannot see each other, so give each its own.
- The exercise catalogs and threat feeds need an account and allow it 120 requests per five minutes. The server asks NVD, GitHub and Artifact Hub only what the labs refer to, keeps the answers for hours, and leaves a source that fails alone for five minutes. The live log at `/ws/logs` is open to administrators only.
- Sign-ins that were refused are kept for 30 days and shown in the audit log section of the admin panel. A name that belongs to no account is not stored, because people sometimes type their password there.
- The free plan opens three AppSec labs, the first of each category, and two InfraSec labs: the first easy ones of the oldest groups of the CISA feed, with different code, because new entries rarely move them. Pro opens all labs and the Incident Archive and raises the mentor limit to 100 (`app/services/plans.py`). The server checks this on every request; the catalogs list locked labs without their text, code or hint. Pro cannot be bought yet: an administrator gives it to an account under "Users". Administrators can open everything.
- The AI mentor answers 30 questions a week for each lab by default. Administrators change this for the free plan in the settings, or for single accounts under "Users"; with 0 the mentor does not answer.
- Administrators can write to students from the panel. The message begins a conversation in "Help & Support" and is announced by e-mail unless the student has switched that off.
- "Make a copy" in the admin panel copies an SQLite database into `data/backups`. The copies can be downloaded, restored and deleted there after the administrator has confirmed their identity again. A copy is not encrypted and holds every e-mail address and password hash. It does not hold `.env` or the lab catalogs, which are files. Restoring first copies the present state, keeps the audit log, and signs everybody out. To restore a downloaded copy, put it back into `data/backups` under its own name. A PostgreSQL database has to be copied with `pg_dump`.
- Create a new administrator interactively with `python -m scripts.create_admin`. The command leaves existing accounts untouched. A username alone never grants privileges.
- Turn on "2FA is required from administrators" in the admin settings before opening the site to others. Administrators then need an authenticator app or email codes; set up your own first.
- Configure `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER` and `SMTP_PASSWORD` for email verification and recovery. With mail delivery configured, registration sends a six-digit code to the address and creates the account only once the code is entered; without it, accounts are created at once and startup logs a warning. An email address changes only after the code sent to the new address is entered, so it cannot be changed without mail delivery. Configure `GEMINI_API_KEY` for the mentor. Logging out invalidates all sessions for that account.
- Sign in with Google (OpenID Connect) appears once `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` are set. Write the values without quotes. In the Google Cloud console create an OAuth client of type "Web application" and add `<site address>/api/v1/auth/google/callback` as an authorised redirect URI, for example `http://localhost:8000/api/v1/auth/google/callback`. Set `GOOGLE_REDIRECT_URI` to that address when a reverse proxy hides the public one. A Google account is recognised by its fixed identifier (`sub`), never by its e-mail: the owner of an existing account signs in with the password and connects Google under Settings, Security. 2FA, bans and the registration switch apply to Google sign-in too. An account without a password confirms sensitive actions by signing in with Google again; Google does not promise to ask for its password at that point, so turn on 2FA where that matters.
- The background translator uses the same `GEMINI_API_KEY` and provider quota, independently of learner mentor limits. It checks the local AppSec and InfraSec catalogs and the current KEV exercises at startup and once per minute after each pass. Only published exercise text and public KEV summaries are sent for translation. It never includes the editor buffer, starter files, or learner accounts.
- Reviewed Georgian entries in `app/locales/labs.ka.json` and matching revisions in `app/locales/kev.ka.json` take precedence. New translations are cached by source text in the application's `lab_translations_ka` table. Keep the database persistent across deployments. The original text stays available if translation is pending, the provider fails, or the key is missing.
- Static patch checks work independently of Docker. The optional terminal requires an isolated lab daemon with the lab images already provisioned. Compose uses `LAB_DOCKER_HOST` and does not mount the host socket. Use one application worker for the in-memory session registry and catalog updates.
- Local curriculum edits update JSON files. Persist those files separately if edits must survive container replacement. Live missions are read-only. XP history is preserved. Progress uses active IDs only, since a historical numeric live ID cannot reliably identify a CVE.
- Run `python -m pytest tests test_curriculum.py`. Tests use temporary SQLite databases.
