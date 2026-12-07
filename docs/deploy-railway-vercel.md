# Deploying on Railway and Vercel

This is the step-by-step setup for one way to host Yarrow:

| Part                          | Where                        | How it is deployed                                                |
| ----------------------------- | ---------------------------- | ----------------------------------------------------------------- |
| backend (FastAPI)             | Railway                      | `railway up` from this repository                                 |
| worker (default queue + beat) | Railway                      | `railway up`                                                      |
| worker-ocr (OCR queue)        | Railway                      | `railway up`                                                      |
| Postgres, Redis               | Railway                      | Railway databases                                                 |
| object storage                | Railway Storage Bucket       | `railway bucket create` (any S3-compatible store works)           |
| frontend (Next.js)            | Vercel                       | Vercel's Git integration                                          |
| OCR inference                 | Modal                        | see [ocr_cluster/modal/README.md](../ocr_cluster/modal/README.md) |
| email                         | Resend (HTTPS API, not SMTP) |                                                                   |

The rules every deployment must meet, whatever the platform, are in
[deployment.md](deployment.md). Read its section 2 first: with
`ENVIRONMENT=production` the backend and both workers refuse to start until
those settings are right, and they print which ones are wrong.

Two platform limits shaped this layout:

- **Railway's free plan allows five services per project.** Backend, worker,
  worker-ocr, Postgres and Redis use all five, so the frontend is on Vercel.
  The storage bucket did not count against the limit.
- **Railway blocks outbound SMTP below its Pro plan**, so the backend sends
  mail through Resend's HTTPS API (`RESEND_API_KEY`) instead.

## 1. Prerequisites

Here are the components required for deploying the frontend, backend, worker, and worker-ocr:

- **Resend**: an account, a sending domain you own added under Domains, with
  the DNS records it gives you, and showing **Verified**. The sender address (`EMAIL_FROM`) must be on that
  domain, for example `Yarrow <no-reply@acezxn.net>`. Gmail and other shared
  addresses cannot be used as the sender.
- **Modal**: the deployed OCR endpoint from `modal deploy ocr_cluster/modal/yarrow_ocr.py` and its proxy token. See [ocr_cluster/modal/README.md](ocr_cluster/modal/README.md) for more details.
- **SECRET_KEY**: generated in section 3 straight into Railway.
- **The Railway CLI**: `npm i -g @railway/cli`, `railway login`, then
  `railway link` in the repository root to select the project.

## 2. Railway Service Creation

```bash
railway add --database postgres
railway add --database redis
railway add --service backend
railway add --service worker
railway add --service worker-ocr
railway bucket create
```

The variable references below use the database service names `Postgres` and
`Redis` exactly as Railway creates them. They are case-sensitive.

1. **Build and start.**

   | Service      | Settings > Build > Dockerfile Path | Settings > Deploy > Custom Start Command                                        | Healthcheck Path                |
   | ------------ | ---------------------------------- | ------------------------------------------------------------------------------- | ------------------------------- |
   | `backend`    | `backend/Dockerfile`               | (empty: the Dockerfile's command)                                               | `/api/v1/health`, timeout 300 s |
   | `worker`     | `worker/Dockerfile`                | `celery -A app.celery_app worker -Q default --concurrency=2 --loglevel=info -B` | (none)                          |
   | `worker-ocr` | `worker/Dockerfile`                | `celery -A app.celery_app worker -Q ocr --concurrency=3 --loglevel=info`        | (none)                          |

   Set the restart policy of all three to "On failure", 10 retries.

   About the backend's health check:
   - It allows 300 s because the backend applies the database migrations
     before it starts serving. On the first deploy, a few
     `Attempt #n failed with service unavailable` lines are normal.
   - Railway probes the container directly over plain HTTP. `/api/v1/health`
     is the one path that answers plain HTTP even with `ENFORCE_HTTPS=true`;
     every other path redirects to HTTPS.
   - The probe goes to the port in `PORT`, so the backend sets `PORT=8000`
     (section 3).

   From the CLI, `railway environment edit --service-config` did not apply
   these settings (CLI 5.78). The GraphQL API does, for example:

   ```bash
   railway api 'mutation { serviceInstanceUpdate(serviceId: "<id>", environmentId: "<id>",
     input: { dockerfilePath: "worker/Dockerfile", startCommand: "celery ..." }) }'
   ```

   `railway status --json` lists the service and environment ids.

2. **Redis persistence.** Redis holds the token denylist (logouts), which
   must survive a restart. Set Redis > Settings > Deploy > Custom Start
   Command to the template's command with the append-only options added:

   ```
   /bin/sh -c "rm -rf $RAILWAY_VOLUME_MOUNT_PATH/lost+found/ && exec docker-entrypoint.sh redis-server --requirepass \"$REDIS_PASSWORD\" --dir $RAILWAY_VOLUME_MOUNT_PATH --save 60 1 --appendonly yes --appendfsync everysec"
   ```

3. **Public domain for the backend.**

   ```bash
   railway domain --service backend --port 8000
   ```

`worker` must stay at **one replica**: it runs the Celery beat scheduler,
and a second copy would run every scheduled task twice. Do not raise its
replica count (Settings > Deploy > Replicas).

## 3. Variables

Set these with
`railway variable set --service <name> --skip-deploys 'KEY=VALUE' 'KEY2=VALUE2' ...`,
or paste them into the service's Variables > Raw Editor. Use single quotes in
the shell, so it leaves the `${{...}}` references alone. Railway fills those
in from the other services.

Set secrets with `--stdin`, which reads the value from a prompt or a pipe, so
it stays out of your shell history:

```bash
railway variable set --service backend --skip-deploys --stdin RESEND_API_KEY
```

### All three Railway services

```
ENVIRONMENT=production
POSTGRES_HOST=${{Postgres.PGHOST}}
POSTGRES_PORT=${{Postgres.PGPORT}}
POSTGRES_USER=${{Postgres.PGUSER}}
POSTGRES_PASSWORD=${{Postgres.PGPASSWORD}}
POSTGRES_DB=${{Postgres.PGDATABASE}}
CELERY_BROKER_URL=redis://default:${{Redis.REDISPASSWORD}}@${{Redis.REDISHOST}}:${{Redis.REDISPORT}}/1
CELERY_RESULT_BACKEND=redis://default:${{Redis.REDISPASSWORD}}@${{Redis.REDISHOST}}:${{Redis.REDISPORT}}/2
S3_ENDPOINT=<bucket endpoint>
S3_BUCKET_NAME=<bucket's full S3 name>
S3_REGION=auto
S3_ACCESS_KEY=<bucket access key>
S3_SECRET_KEY=<bucket secret key>
USE_LOCAL_STORAGE=false
```

**Bucket values.** `railway bucket credentials --bucket <name>` shows the
endpoint (`https://t3.storageapi.dev`), the region and the bucket's full S3
name. The full name is the display name plus a random suffix, for example
`enclosed-gyoza-trsxuzgtix` for the bucket shown as `enclosed-gyoza`, and that
full name is what `S3_BUCKET_NAME` needs. The storage code uses path-style URLs,
which this endpoint accepts. Set the two keys with `--stdin` on each service,
or pipe them across without displaying them:

```bash
for s in backend worker worker-ocr; do
  railway bucket credentials --bucket <name> --json \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["accessKeyId"])' \
    | railway variable set --service $s --skip-deploys --stdin S3_ACCESS_KEY
  railway bucket credentials --bucket <name> --json \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["secretAccessKey"])' \
    | railway variable set --service $s --skip-deploys --stdin S3_SECRET_KEY
done
```

To use Cloudflare R2 or another S3-compatible store instead, set its
endpoint, bucket name and keys the same way.

### backend

```
PORT=8000
VALKEY_HOST=${{Redis.REDISHOST}}
VALKEY_PORT=${{Redis.REDISPORT}}
VALKEY_PASSWORD=${{Redis.REDISPASSWORD}}
SECRET_KEY=<secret, see below>
ENFORCE_HTTPS=true
FORWARDED_ALLOW_IPS=*
NEXT_PUBLIC_APP_URL=https://<your-project>.vercel.app
RESEND_API_KEY=<secret: Resend API key>
EMAIL_FROM=Yarrow <no-reply@your-verified-domain>
INFERENCE_SERVICE_URL=<Modal endpoint>/layout-parsing
```

Generate `SECRET_KEY` straight into Railway:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))" \
  | railway variable set --service backend --skip-deploys --stdin SECRET_KEY
```

- `NEXT_PUBLIC_APP_URL` is the Vercel address from section 5. It goes into
  emailed links, and it is the **only** origin the API accepts browser
  requests from (CORS). Until it is right, the frontend cannot call the API.
  A placeholder passes the startup check, so nothing warns you.
- `FORWARDED_ALLOW_IPS=*` is safe here only because the backend's public
  address is reachable solely through Railway's proxy, whose address is not
  fixed. Without it, `ENFORCE_HTTPS` redirects every request forever.
- With `RESEND_API_KEY` set, no `SMTP_*` variable is needed or read.

### worker

```
PAGE_COUNTERS_REDIS_URL=redis://default:${{Redis.REDISPASSWORD}}@${{Redis.REDISHOST}}:${{Redis.REDISPORT}}/3
STORAGE_SWEEP_ENABLED=true
STORAGE_SWEEP_DRY_RUN=true
```

Leave the storage sweep in dry-run mode for its first nightly run, review what
it reports in the worker log, then set `STORAGE_SWEEP_DRY_RUN=false`.

### worker-ocr

```
PAGE_COUNTERS_REDIS_URL=redis://default:${{Redis.REDISPASSWORD}}@${{Redis.REDISHOST}}:${{Redis.REDISPORT}}/3
INFERENCE_SERVICE_URL=<Modal endpoint>/layout-parsing
INFERENCE_API_KEY=<secret: Modal key>.<Modal secret>
MODAL_KEY=<secret: Modal key>
MODAL_SECRET=<secret: Modal secret>
```

The worker waits up to 900 seconds (`INFERENCE_TIMEOUT_SECONDS`) for a page,
which covers Modal's cold start after an idle period. Do not lower it.

***Note: make sure to check any leftover placeholders (Eg. <secret: Modal key>) to prevent deployment failures***

## 4. Deploy the Railway services

```bash
railway variable set --service backend --skip-deploys "BUILD_COMMIT=$(git rev-parse HEAD)"
railway up --service backend --ci
railway up --service worker --ci
railway up --service worker-ocr --ci
```

## 5. Deploy the frontend on Vercel

1. In Vercel, Add New > Project, and import this GitHub repository.
2. **Root Directory**: `frontend`. Vercel detects Next.js and runs
   `npm run build` (`next build --webpack`). The Dockerfile is not used.
3. **Node.js version** (Settings > Build and Deployment): 24.x, the version
   the Dockerfile uses.
4. **Environment variable**: `NEXT_PUBLIC_API_URL=https://<backend domain>`,
   for Production. It is built into the browser bundle, so after changing it,
   redeploy.
5. Deploy. Then set the backend's `NEXT_PUBLIC_APP_URL` to the Vercel
   production address (`https://<your-project>.vercel.app`, or your own
   domain). Setting the variable without `--skip-deploys` redeploys the
   backend with it.

## 6. Create the First Account

```bash
railway ssh --service backend
python -m app.db.create_account admin@example.edu --admin
```

Then run the smoke check from [deployment.md](deployment.md), section 4,
with `SMOKE_BASE_URL` set to the backend's address and
`SMOKE_FRONTEND_ORIGIN` set to the Vercel address.

## Troubleshooting

| Symptom                                                                                  | Cause                                                                                                                                                                              |
| ---------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Log says `Configuration error: the backend will not start with ENVIRONMENT=production`   | A setting in [deployment.md](deployment.md) section 2 is missing or unsafe. The message names each one.                                                                            |
| `password authentication failed for user "yarrow"`, or `Error connecting to valkey:6379` | The service has no database variables and is using the development defaults. Set the variables in section 3.                                                                       |
| Health shows `"valkey": "unavailable"`; logs say `invalid username-password pair`        | Redis's start command lost its `/bin/sh -c` wrapper, so its password is the literal text `$REDIS_PASSWORD`. Fix it as in section 2, step 2, then deploy Redis anew (not Redeploy). |
| `Healthcheck failed!` although the log shows `Uvicorn running on http://0.0.0.0:8000`    | `PORT` is not `8000`, so Railway probes another port.                                                                                                                              |
| Uploads fail with `NoSuchBucket`                                                         | `S3_BUCKET_NAME` is the display name or a made-up name. Use the full name from `railway bucket credentials`.                                                                       |
| Sign-up works, but no verification email arrives                                         | The sending domain is not verified in Resend, or `EMAIL_FROM` is not on it. The backend log names Resend's reason (`Resend refused the email ...`).                                |
| The frontend loads, but every API call fails with a CORS error                           | The backend's `NEXT_PUBLIC_APP_URL` is not exactly the address in the browser's address bar.                                                                                       |
| API calls go to `localhost:8000`                                                         | `NEXT_PUBLIC_API_URL` was not set in Vercel when the frontend was built. Set it and redeploy.                                                                                      |
| OCR pages fail with timeouts after an idle period                                        | Modal cold start. Check `INFERENCE_TIMEOUT_SECONDS` was not lowered below 900.                                                                                                     |
| `Free plan resource provision limit exceeded`                                            | The project already has five services. Remove an unused one or upgrade the plan.                                                                                                   |
