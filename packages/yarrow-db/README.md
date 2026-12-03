# Yarrow DB

This is the shared db model definition for yarrow. Any party that requires accessing the db would reference the definition here.

## Directory Structure

```text
.
└── src
    └── yarrow_db
        ├── config.py                       # Database configurations
        ├── models/                         # Database model definitions
        └── session.py                      # Database session helpers         
```

## Example Usage

```python
from sqlalchemy import select
from yarrow_db.models import User
from yarrow_db.session import get_async_session_maker


async def count_admins() -> int:
    async with get_async_session_maker()() as session:
        result = await session.execute(select(User).where(User.is_admin))
        return len(result.scalars().all())
```

## Creating accounts

Do not insert `User` rows by hand to set up an environment.

- Development sample accounts: `cd backend && python -m app.db.seed`. The
  script (`backend/app/db/seed.py`) runs only with `ENVIRONMENT=development`
  and marks every row it creates (`is_sample_account`), which is what keeps
  those accounts out of staging and production.
- Real accounts, in any environment:
  `python -m app.db.create_account <email> [--admin]`.

See `docs/deployment.md`.
