# Deploying Yarrow: required settings and the release smoke check

This covers what a staging or production deployment must configure, how to
create its first accounts, and the check that has to pass before a release
(NFR-23). Local development needs none of it: `cp .env.example .env` and
`docker compose up --build` still work as they are.

## 1. Choose the environment

Every service reads `ENVIRONMENT`:

| Value | Meaning |
| --- | --- |
| `development` (default) | Local work. The defaults in `.env.example` and the sample accounts are accepted. |
| `staging` | A deployed copy used to rehearse a release. Held to the same rules as production. |
| `production` | The real thing. |

Any other value (for example `prod`) stops the service rather than being
read as development. That includes an empty value: `ENVIRONMENT=` in an env
file or a platform console is an error, not development. Only leaving the
variable out altogether means development, so a deployment must always set
it explicitly. (`docker-compose.yml` passes it as `${ENVIRONMENT-development}`,
without the colon, for exactly this reason.)

`docker-compose.yml` in this repository is the **development** stack. It
publishes the database, Valkey and object-store ports, mounts the source
tree, and runs Mailpit, a mail catcher whose inbox is an open web page on
port 8025. Do not deploy it as it is. A deployed stack must not contain the
`mailpit` service at all (remove it and the backend's `depends_on` entry for
it) and must point `SMTP_HOST` at a real mail server.

## 2. Required settings

With `ENVIRONMENT=staging` or `production`, the backend and the worker check
their settings when they start. If any setting below is missing, empty, or
still the value published in this repository, the service does not start. It
prints one error that lists every offending setting by name. Values are never
printed.

```text
Configuration error: the backend will not start with ENVIRONMENT=production because 2 setting(s) are unsafe or missing:
  - SECRET_KEY is still set to a known development default
  - SMTP_HOST is missing or empty (verification and password reset emails would not be sent)
Set them in the deployment's environment (see docs/deployment.md). Development defaults are accepted only with ENVIRONMENT=development.
```

| Setting | Checked by | Rule outside development |
| --- | --- | --- |
| `SECRET_KEY` | backend | Set, at least 32 characters, not the default from `.env.example`. Generate one with `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`. |
| `POSTGRES_PASSWORD` | backend, worker | Set, not `yarrow_password`. |
| `POSTGRES_HOST`, `POSTGRES_DB`, `POSTGRES_USER` | backend, worker | Not empty. |
| `S3_ACCESS_KEY`, `S3_SECRET_KEY` | backend, worker | Set, not `rustfsadmin`. On AWS with an instance or task role, leave both keys **and** `S3_ENDPOINT` empty instead (an empty value is read as unset, so the role is used). Not checked when `USE_LOCAL_STORAGE=true`. |
| `SMTP_HOST` | backend | Set to a real mail server, not the development mail catcher (`mailpit` or `yarrow_mailpit`, in any letter case). Sign-up and password reset depend on it. Not needed, and not checked, when `RESEND_API_KEY` is set. |
| `RESEND_API_KEY` | backend | Optional. When set, mail is sent through Resend's HTTPS API and every `SMTP_*` setting is ignored. Use it where outbound SMTP is blocked (Railway below the Pro plan). `EMAIL_FROM` must then be on a domain verified with Resend. |
| `SMTP_PASSWORD` | backend | Set whenever `SMTP_USER` is set. |
| `SMTP_USE_TLS` | backend | `true` whenever `SMTP_USER` or `SMTP_PASSWORD` is set, so the mail login is never sent unencrypted. (`.env.example` has `false`, for Mailpit.) |
| `LOG_EMAIL_BODIES` | backend | `false`. When on, verification codes and reset links are written to the log. |
| `EMAIL_FROM` | backend | A real sender address, `name@domain` or `Name <name@domain>`, on one line. Not empty, and not on the `yarrow.local` placeholder domain. |
| `NEXT_PUBLIC_APP_URL` | backend | A valid `http://` or `https://` address: the public address of the frontend, with no user name, query string or fragment. Not `localhost`, a `*.localhost` name or a loopback address (`127.x.x.x`, `::1`) in any spelling, including shorthand such as `127.1`. It is the link put into emails, and its origin is the only one whose pages may call the API from a browser (CORS). In production it must start with `https://`. |
| `ENFORCE_HTTPS` | backend | `true` in production. Staging may leave it off to run on plain HTTP. |

Also set, though the services cannot check them for you:
`FORWARDED_ALLOW_IPS` to the TLS proxy's address (without it,
`ENFORCE_HTTPS` redirects forever), and `NEXT_PUBLIC_API_URL` for the
frontend.

Keep real values in the deployment platform's secret store or in an
uncommitted `.env`. Never put them in `.env.example`, `docker-compose.yml`
or anywhere else in the repository.

Secrets are supplied to the container at runtime, as environment variables
(the platform's secret store, or `docker run --env-file`). They are never
built into an image: `.dockerignore` keeps every `.env` file, at any depth
(`backend/.env`, `worker/.env`), out of the build context. Do not add a
`COPY` of an env file to a Dockerfile, and do not pass a secret as a build
argument.

A database password may contain any character, including `%`, `@`, `:` and
`/`. It is passed to the database driver as it is and is never printed.

To test a configuration without starting anything, run the preflight **in
the service's own environment** and say which mode you expect:

```bash
docker compose exec backend python -m app.core.config_checks --expect production
```

Without Docker, run it from `backend/` in a shell that has the deployment's
environment variables set (the same ones the service is started with):

```bash
cd backend && python -m app.core.config_checks --expect production
```

It prints the mode it actually ran in. It exits 0 when that mode is the
expected one and the configuration is acceptable, and 1 otherwise, with the
error above or with a message that the expected mode was not in effect.

Always pass `--expect staging` or `--expect production` when checking a
deployment. The settings are read from the process environment and from a
`.env` file in the **current directory only**: a `.env` in the repository
root is not read after `cd backend`. A shell that did not load the
deployment's settings runs in development mode, where nothing is checked;
without `--expect` that would look like a pass. The backend container runs
the check (without `--expect`) before the migrations.

## 3. Accounts

### Sample accounts are development-only

`python -m app.db.seed` creates `admin@yarrow.local` and `user@yarrow.local`
with the passwords listed in the README. Those passwords are public, so:

- With `ENVIRONMENT=staging` or `production` the seed script creates nothing
  and exits with an error.
- Every row the seed creates is marked in the database
  (`users.is_sample_account`). The marker is permanent: changing the
  account's email and password in account settings does not remove it.
- Outside development, login and every authenticated request refuse a marked
  account, those two emails, and those two passwords on any account. This
  holds even if the rows already exist, for example in a database first set
  up in development mode. Delete such rows when you find them.
- A token issued in development mode stops working outside development, for
  every account, so nobody carries a development session into a deployment.
  Everyone signs in again under the deployed rules.
- Sign-up, password reset and password change refuse those passwords, so
  nobody can choose a password that login would then reject. The password
  confirmation for changing a profile and deleting an account refuses them
  too. An account that still has a documented password can do nothing
  outside development until its password is reset by email ("Forgot
  password").

**Do not promote a development database to staging or production.** Start
deployed environments from an empty, migrated database. The safeguards above
are a second line of defense. Migration `0034` marks older rows only where
the seed identity is certain: rows that still have a sample email. It does
not mark an account for having a documented password under another email,
because that may be a real person's account and the marker is permanent;
such an account is refused at login until its password is reset. See "Known
limits" for the case this leaves open.

### Creating real accounts

Use `create_account`. The password is read from the
`YARROW_ACCOUNT_PASSWORD` environment variable, or asked for at the prompt
when that is unset. It is never a command-line argument.

```bash
cd backend
python -m app.db.create_account admin@example.edu --admin
```

In Docker: `docker compose exec backend python -m app.db.create_account admin@example.edu --admin`

The account is created verified and active. The usual password rules apply
(at least 8 characters), and the sample emails and passwords are refused. If
the email already has an account, including one created a moment ago by a
second run of the same command, it says so and exits 1.
Everyone else signs up through the app.

Create one ordinary (non-admin) account this way for the smoke check, and
store its password with the deployment's other secrets.

## 4. The smoke check

`scripts/smoke_check.py` verifies a running deployment. It needs only
Python 3.11+, nothing installed.

```bash
SMOKE_BASE_URL=https://staging.example.edu \
SMOKE_EMAIL=smoke-check@example.edu \
SMOKE_PASSWORD='...' \
SMOKE_EXPECTED_COMMIT="$(git rev-parse HEAD)" \
python3 scripts/smoke_check.py
```

`SMOKE_BASE_URL` is the address of the backend API (the one that serves
`/api/v1/health`). It must be `https://`: the check sends the test account's
password to it. Plain `http://` is accepted only for the machine the check
runs on (`localhost`, `127.0.0.1`) and only with
`SMOKE_ALLOW_LOOPBACK_HTTP=true`, which is how CI checks a fresh build. The
deployed job never allows it. A
redirect to any other scheme, host or port fails the check rather than being
followed, so the password and token never leave that address.

| Check | Passes when |
| --- | --- |
| startup | The API answers at all within `SMOKE_STARTUP_TIMEOUT_SECONDS` (default 60). |
| health | `GET /api/v1/health` reports healthy, **and** reports both `database` and `valkey` as `connected`. A reply that leaves one out fails. |
| mode | The health response says the deployment runs in `staging` or `production` mode (exactly `SMOKE_EXPECTED_ENVIRONMENT` when that is set). A deployment in development mode fails here even if it has no sample accounts. |
| commit | The health response reports the commit in `SMOKE_EXPECTED_COMMIT`. Skipped when that variable is not set; the release gate always sets it. |
| auth wall | `GET /api/v1/auth/me` without a token is refused with 401. |
| browser | The API answers a browser preflight for a signed-in request from `SMOKE_FRONTEND_ORIGIN` (the frontend's origin, for example `https://yarrow.example.edu`) with permission. Skipped when that variable is not set. Without it a deployment can pass every other check while the real frontend is blocked. |
| sign-in | The test account logs in and reads its own profile with the token. |
| samples | Neither `admin@yarrow.local` nor `user@yarrow.local` is accepted with its documented password. |

It stops at the first failure, says which check failed and why, and never
prints the password or token.

| Exit status | Meaning |
| --- | --- |
| 0 | Every check passed. |
| 1 | A check failed. The last lines say which one. |
| 2 | The check was not configured (a `SMOKE_*` variable is missing or not acceptable). |

For the commit check, the backend has to know which commit it was built
from. Build the image with
`docker build --build-arg BUILD_COMMIT=$(git rev-parse HEAD) -f backend/Dockerfile .`,
or set the `BUILD_COMMIT` environment variable on the backend. The health
endpoint reports it as `commit` (`unknown` when unset), next to
`environment`. Neither is a secret.

Against a local development stack, where the sample accounts are allowed,
add `SMOKE_ALLOW_LOOPBACK_HTTP=true SMOKE_ALLOW_SAMPLE_ACCOUNTS=true`: the
last check is then skipped. The second flag cannot weaken a deployment
check. It is refused unless `SMOKE_BASE_URL` is this machine, and the check
fails unless the target then reports development mode.

## 5. Release gate

A release goes ahead only when the smoke check exits 0 against the commit
being released. Three things enforce that. The first two need a one-time
setup in the GitHub repository settings, which cannot be checked into the
repository.

### One-time setup

1. **Branch protection for `main`**: mark "Smoke check (this commit, staging
   mode)" as a required status check. The workflow runs on every pull
   request, whatever files it changes, so the check always reports.
2. **GitHub environments** `staging` and `production` (Settings >
   Environments). In each, store that deployment's own values together:
   - variable `SMOKE_BASE_URL`: the backend's `https://` address;
   - variable `SMOKE_FRONTEND_ORIGIN` (recommended): the frontend's origin,
     so the check also proves that the frontend can call the API;
   - secrets `SMOKE_EMAIL` and `SMOKE_PASSWORD`: the smoke-check account
     created in that deployment.

   Because the address lives next to the credentials, one environment's
   password cannot be sent to another address: the workflow takes no URL
   from the person who starts it. Add required reviewers to `production`.

### What runs

1. **Every pull request and push to main** (Smoke check workflow,
   `.github/workflows/smoke-check.yml`). It starts the backend from that
   commit in staging mode and runs the check against it, including the mode
   and commit checks. A failure shows as a failed check on the pull request
   and, with the branch protection above, blocks the merge.
2. **Before each release** (Release gate workflow,
   `.github/workflows/release.yml`). Deploy the release commit to staging,
   then: Actions > Release gate > Run workflow, on that commit. Its
   `staging-smoke` job runs the check against the staging environment's
   address and requires the deployment to report that exact commit. The
   `promote` job needs `staging-smoke`, so it cannot start after a failed or
   skipped check, or when staging is running a different commit.
3. **After deploying to production**: Actions > Smoke check > Run workflow,
   target `production`.

The repository does not automate deployment itself, so the gate cannot
physically stop someone from deploying by hand. What it does: the `promote`
job is the only approved path, it is where an automated production deploy
step must be added, and the release pull request must link the passing
Release gate run.

When a check fails, the run is red, the failed check and its reason are at
the top of the run page, and the release waits until the cause is fixed and
a new run passes. Do not work around a failure by setting
`ENVIRONMENT=development` on a deployment: that turns the safeguards off,
and the `mode` check then fails the smoke check.

## Known limits

These are accepted for now and not enforced by anything in the repository.

- **The reported commit is an environment variable.** `BUILD_COMMIT` can be
  set, or overridden, when the container starts, so the smoke check's commit
  check trusts the deployment's own statement. Build the image with
  `--build-arg BUILD_COMMIT=...` and do not set the variable at runtime;
  making that impossible (a value baked into the image only) is future work.
- **GitHub environments are not restricted to a branch.** Anyone who can run
  workflows can run the Smoke check or Release gate from any branch against
  `staging` or `production`. In Settings > Environments, limit each
  environment's deployment branches to the release branch (`main`) and add
  required reviewers.
- **Sample admins renamed before migration `0034`.** A sample account that
  was given a new email before the marker existed looks like a real account.
  A deployed database must be created fresh and migrated; never promote a
  development database.

## Release checklist

- [ ] `ENVIRONMENT` is explicitly `staging` or `production` on the backend and worker.
- [ ] `python -m app.core.config_checks --expect <mode>` exits 0 in the service's own environment.
- [ ] The deployed stack has no Mailpit service.
- [ ] The database started empty: it was never run in development mode and never seeded with `app.db.seed`. Accounts were created with `app.db.create_account` or by sign-up.
- [ ] The backend reports its commit (`BUILD_COMMIT`).
- [ ] The Smoke check workflow passed for the release commit.
- [ ] The Release gate workflow passed for the release commit on staging.
- [ ] The Smoke check workflow passed with target `production` after deploying.
