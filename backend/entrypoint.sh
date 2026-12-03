#!/bin/sh
# Apply pending database migrations before starting the command.
# `alembic upgrade head` is a no-op when the schema is already at head.
# The retry covers a database that is not accepting connections yet and a
# concurrent container applying the same migrations at the same time.
set -e

# NFR-23. In staging and production, stop here with one readable error if a
# critical setting is missing or still a development default. Checked before
# the migrations so an unsafe deployment never touches the database, and so
# the retry loop below does not hide the message. A no-op in development.
python -m app.core.config_checks

for attempt in $(seq 1 30); do
    if alembic upgrade head; then
        break
    fi
    if [ "$attempt" -eq 30 ]; then
        echo "entrypoint: giving up after 30 failed migration attempts" >&2
        exit 1
    fi
    echo "entrypoint: migration attempt $attempt failed, retrying in 2s" >&2
    sleep 2
done

exec "$@"
