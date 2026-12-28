# 🛍️ Store API: REST API with FastAPI, JWT auth and a database

A production-style REST API for a small online store: **users with JWT authentication**, a **product catalog**
(CRUD, search, filters, sorting, pagination) and **orders with stock control**. Interactive docs are generated
automatically.

![CI](../../actions/workflows/ci.yml/badge.svg)

![Demo](docs/demo.gif)

*Demo of the project running. Full-quality video: [docs/demo.mp4](docs/demo.mp4)*

## Run it

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open **http://localhost:8000/docs** to try every endpoint in the browser (Swagger UI).

Or with Docker:

```bash
docker build -t store-api .
docker run -p 8000:8000 -e SECRET_KEY=$(openssl rand -hex 32) -v store-data:/data store-api
```

## Endpoints

| Method | Path | Who | What |
|---|---|---|---|
| POST | `/auth/register` | anyone | create an account (the first account becomes admin) |
| POST | `/auth/login` | anyone | get a JWT access token |
| GET | `/auth/me` | logged in | current user |
| GET | `/products` | anyone | list with `q`, `category`, `min_price`, `max_price`, `in_stock`, `sort`, `page`, `size` |
| GET | `/products/{id}` | anyone | product details |
| POST / PATCH / DELETE | `/products...` | admin | create, partial update, soft delete |
| POST | `/orders` | logged in | place an order (checks and reserves stock) |
| GET | `/orders` | logged in | my orders |
| POST | `/orders/{id}/cancel` | owner or admin | cancel and return the stock |

## Business rules worth noting

- **No overselling**: an order fails as a whole if any item lacks stock; nothing is changed partially.
- The same product repeated in one order is merged before the stock check.
- Cancelling returns the stock; cancelling twice is rejected.
- Users can't see or cancel other users' orders (a 404 is returned, so nothing leaks).
- Products are **soft-deleted** to keep order history intact.
- Prices use `Decimal`; inputs are validated (positive prices, 2 decimals, SKU format, email format, password length).
- Passwords are hashed with PBKDF2-SHA256 and a per-user salt; tokens expire.

## Configuration

| Variable | Default | Notes |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./store.db` | e.g. `postgresql+psycopg://user:pass@host/db` |
| `SECRET_KEY` | dev-only value | **set a long random value in production** |
| `TOKEN_MINUTES` | `60` | token lifetime |

## Tests

```bash
pytest -q
```

28 tests, each on a fresh in-memory database: registration and login, invalid/expired tokens, admin-only routes,
input validation, search/filter/sort/pagination, soft delete, order totals, overselling, all-or-nothing orders,
cancellation and access between users. They run on GitHub Actions on every push.

## Stack

Python · FastAPI · SQLAlchemy 2.0 · Pydantic v2 · PyJWT · SQLite/PostgreSQL · Docker · pytest

---
Built by **Danielli Larkin**: QA & AI Engineer with a strong background in API automation.
