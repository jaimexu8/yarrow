"""HTTP-level protections for credentials in transit (NFR-6).

- Auth responses carry passwords, codes and tokens, so they are marked
  ``Cache-Control: no-store``: no browser or proxy may keep a copy
  (required for token responses by RFC 6749, section 5.1).
- ``X-Content-Type-Options: nosniff`` stops browsers from guessing a
  response's type and running it as something else.
- With ``ENFORCE_HTTPS`` on, plain-HTTP requests are redirected to HTTPS and
  every response tells browsers to only ever use HTTPS for this site (HSTS).
  Off by default, because local development runs on http://localhost.
  Behind a proxy that terminates TLS, uvicorn must trust that proxy's
  X-Forwarded-Proto header: set FORWARDED_ALLOW_IPS to the proxy's address
  (uvicorn reads it from the environment). Otherwise every request looks
  like http and would redirect forever.
- The health check is the one path still answered over plain HTTP. Hosting
  platforms (Railway, load balancers) probe the container directly, without
  TLS or a forwarded scheme, and count a redirect as a failure. It carries no
  credentials and reports only public facts (up or down, the mode, the
  commit), so it gains nothing from HTTPS.
"""

from fastapi import FastAPI, Request
from starlette.middleware.httpsredirect import HTTPSRedirectMiddleware
from starlette.types import Receive, Scope, Send

AUTH_PATH_PREFIX = "/api/v1/auth"
HEALTH_PATH = "/api/v1/health"
HSTS_VALUE = "max-age=31536000; includeSubDomains"  # one year


class HTTPSRedirectExceptHealthMiddleware(HTTPSRedirectMiddleware):
    """Redirects plain HTTP to HTTPS, except the platform health check."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"] == HEALTH_PATH:
            await self.app(scope, receive, send)
            return
        await super().__call__(scope, receive, send)


def install_http_security(app: FastAPI, *, enforce_https: bool) -> None:
    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        if request.url.path.startswith(AUTH_PATH_PREFIX):
            response.headers["Cache-Control"] = "no-store"
            response.headers["Pragma"] = "no-cache"
        if enforce_https:
            response.headers["Strict-Transport-Security"] = HSTS_VALUE
        return response

    if enforce_https:
        # Added last, so it runs first and redirects before any other work.
        app.add_middleware(HTTPSRedirectExceptHealthMiddleware)
