FROM python:3.11-slim@sha256:07d4824036af339fa1b6ef769cc99d9c10a141769538b52b3b597c84f7a7b535

# Build context is the repository root so that the shared ../packages/yarrow-db
# path dependency resolves. The repo layout is preserved inside the image.
WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y gcc libpq-dev && rm -rf /var/lib/apt/lists/*

# Install poetry
RUN pip install poetry==2.5.1

# Copy the shared package first, then the service's dependency manifests
COPY packages/ /app/packages/
COPY backend/pyproject.toml backend/poetry.lock* /app/backend/

WORKDIR /app/backend

# Install dependencies
RUN poetry config virtualenvs.create false \
    && poetry install --no-interaction --no-ansi --no-root

# Copy application code
COPY backend/ /app/backend/

# The commit this image was built from, reported by GET /api/v1/health so the
# release smoke check can verify what is deployed (NFR-23). Pass it with
# `docker build --build-arg BUILD_COMMIT=$(git rev-parse HEAD)`. Declared
# after the dependency layers so that a new commit does not invalidate them.
ARG BUILD_COMMIT=""
ENV BUILD_COMMIT=${BUILD_COMMIT}

# Applies pending Alembic migrations, then runs the container command.
# Compose passes `uvicorn ...` as the command; it becomes the entrypoint's args.
RUN chmod +x /app/backend/entrypoint.sh
ENTRYPOINT ["/app/backend/entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
