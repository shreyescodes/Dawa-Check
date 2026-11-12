# Production 101

Plain-language notes on the operational ideas this project uses. Each entry says what the thing is, why it exists, how this project does it, and how it fails. Entries are added in the phase that first needs them.

---

## Environment variables and secrets (Phase 1)

**What it is.** A setting the program reads from its surroundings when it starts, such as `DATABASE_URL`, instead of having it written in the code.

**Why it exists.** The same code runs on your laptop, in CI and in production, and each needs different values. A password written in code ends up in git history forever, and anyone who can read the repository can read it.

**How we did it.** `src/dawacheck/core/config.py` declares every setting with a type and a safe default. `.env.example` documents them. A real `.env` file is for your machine only and is gitignored. In production the hosting platform's secret store supplies the values.

Two safety rules are built in and tested (`tests/unit/test_settings.py`):

- In staging and production the app **refuses to start** without an explicit `DATABASE_URL`. Silently falling back to a default would hide a misconfiguration until something broke.
- The database password is held as a secret type, so it prints as `**********` in logs and error messages.

**How it fails.**

- A missing or misspelt variable: the app stops at start-up with a message naming the variable. That is the good outcome.
- A secret committed to git: rotate it immediately (create a new one, revoke the old). Deleting the file later does not remove it from history. A secret scanner (gitleaks) runs on every commit and in CI to catch this before it leaves your machine.

---

## Containers and images (Phase 1)

**What it is.** An *image* is a sealed package containing a program and everything it needs to run. A *container* is one running copy of an image.

**Why it exists.** "It works on my machine" stops being a problem: the image that passed the tests is the exact thing that runs in production.

**How we did it.** `infra/docker/api.Dockerfile` and `infra/docker/web.Dockerfile` each build in two stages. The first stage has the build tools and installs dependencies. The second copies only the finished result. The final image is therefore smaller and contains no compilers or package managers for an attacker to use.

Both containers run as a **non-root user**. If the program is ever compromised, the attacker has an ordinary user's permissions inside the container, not an administrator's. CI checks this.

`docker-compose.yml` describes how the pieces fit together locally: database, a one-off migration job, API, web.

**How it fails.**

- A build cannot download something. In Phase 1 the API image hung on a registry that was slow from this network; the fix was to fetch that tool from the registry the other dependencies already use.
- A port is already taken on your machine. This project uses 55432 and 8010 for that reason.
- The image builds but the program crashes at start: look at `docker compose logs api`.

---

## Health checks: liveness and readiness (Phase 1)

**What it is.** Two URLs that a hosting platform calls every few seconds to decide what to do with a container.

- **Liveness** (`/healthz`): "is the process running at all?" If not, the platform restarts it.
- **Readiness** (`/readyz`): "can it serve requests right now?" If not, the platform stops sending it traffic but leaves it running.

**Why it exists.** They answer different questions and must not be mixed up. Suppose the database goes down for a minute. If liveness checked the database, the platform would restart every API container in a loop, which fixes nothing and makes recovery slower. With the split, liveness stays green, readiness goes red, traffic pauses, and everything resumes by itself when the database returns.

**How we did it.** `src/dawacheck/api/health.py`. `/healthz` touches nothing. `/readyz` runs `SELECT 1` against the database with a two-second limit and returns 503 if that fails. The reason for a failure is written to the logs for you and is never shown to the caller, who might be anyone.

Tested by stopping the real database: `/healthz` stayed 200, `/readyz` became 503, and it recovered within a second of the database restarting.

**How it fails.**

- A readiness check that is too strict takes a healthy service out of rotation.
- A check with no time limit hangs, and the platform cannot tell hung from slow. Ours has a limit.
- A check that is too shallow reports healthy while every real request fails. Ours opens a real connection and runs a real query.

---

## Database migrations (Phase 1)

**What it is.** A numbered series of small scripts, each describing one change to the database structure: add a table, add a column. The database remembers which ones it has already run.

**Why it exists.** The database outlives any single version of the code. Migrations let you move it forward one reviewed step at a time, repeat exactly the same steps in testing and production, and step back if a change was wrong.

**How we did it.** Alembic, with the scripts in `src/dawacheck/db/migrations/versions/`. The first one only switches on two PostgreSQL features the search will need. `dawacheck db upgrade` applies whatever has not been applied yet.

In `docker-compose.yml` migrations run as a separate one-off job, and the API starts only after that job succeeds. Running migrations as a *release step*, not inside the API at start-up, means two API containers starting at once can never both try to change the database.

Tests run every migration up, down and up again against a real PostgreSQL (`tests/integration/test_database.py`).

**How it fails.**

- A migration that breaks the *previous* version of the code. During a deploy, old and new code run side by side for a moment. The rule from the spec is "expand, then contract": first add the new thing, deploy code that uses it, and only later remove the old thing.
- A migration that locks a big table and stalls the site. Not a risk yet with no tables; it will be noted when it is.
- A destructive command pointed at the wrong database. `dawacheck db reset` refuses to run unless the environment is local or test.

---

## Structured logs and request IDs (Phase 1)

**What it is.** Each log line is a small data record (JSON) instead of a sentence, and every request gets a unique ID that appears on every line written while handling it.

**Why it exists.** When something goes wrong you need to find all the lines for one request among thousands. With an ID you search for it. The same ID is returned to the caller in the `X-Request-ID` header and in every error response, so a user reporting a problem can give you the exact reference.

**How we did it.** `src/dawacheck/core/logging.py` and `src/dawacheck/api/middleware.py`.

For this project, what the logs leave *out* matters as much as what they contain, because the data is about people's health:

- no client IP addresses;
- no query strings, and no raw URL paths. Only the route *template* is logged, for example `/v1/reports/{id}`, because a real path can contain a private token or anything a user typed;
- no contents of variables in error traces, since a variable may hold text read from a prescription;
- the web server's own access log is switched off, and third-party libraries may only log warnings and errors. This was found by a failing test: a library was writing every full URL at its default level.

Each of these has a test in `tests/unit/`.

**How it fails.**

- Too little logging: an incident you cannot explain.
- Too much logging: private data written somewhere with weaker protection than the database, or a bill for log storage. The rules above target the first.

---

## Continuous integration (Phase 1)

**What it is.** A service that runs all the project's checks automatically on every proposed change, on a clean machine.

**Why it exists.** Checks that depend on someone remembering to run them do not get run. A clean machine also catches "it only works because of something installed on my laptop".

**How we did it.** `.github/workflows/ci.yml` has five jobs: backend checks, integration tests against a real PostgreSQL, web checks, a job that builds the images and tests the whole running system, and a scan for secrets. Each job calls the same `make` targets you run locally, so a pass locally and a pass in CI mean the same thing.

The third-party actions it uses are pinned to an exact commit, not a movable version label, so nobody can change what runs in our CI by re-pointing a label.

**How it fails.**

- "Green because nothing is tested." A pipeline can pass while checking nothing. This is why the architecture tests deliberately plant a violation and require the check to fail.
- Flaky tests that fail at random teach people to ignore red. None are tolerated: integration tests are never skipped and need no retries.
- CI minutes run out on a private repository. The stack job is the slowest; it can be limited to the main branch if that becomes a problem.
