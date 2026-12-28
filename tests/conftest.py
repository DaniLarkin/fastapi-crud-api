import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app


@pytest.fixture
def client():
    """Each test gets a fresh in-memory database."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)

    def override():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override
    yield TestClient(app)
    app.dependency_overrides.clear()


def auth(client, email, password="Secret123!", name="Test User"):
    client.post("/auth/register", json={"email": email, "name": name, "password": password})
    token = client.post("/auth/login", data={"username": email, "password": password}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def admin(client):
    return auth(client, "admin@store.com", name="Admin")  # first user = admin


@pytest.fixture
def customer(client, admin):
    return auth(client, "customer@store.com", name="Customer")


@pytest.fixture
def products(client, admin):
    data = [("MUG-01", "QA Mug", "kitchen", "12.50", 10), ("KEY-01", "Mechanical Keyboard", "electronics", "120.00", 3),
            ("MOU-01", "Wireless Mouse", "electronics", "25.00", 0), ("LMP-01", "Desk Lamp", "office", "40.00", 7)]
    return [client.post("/products", headers=admin, json={"sku": s, "name": n, "category": c, "price": p, "stock": st}).json()
            for s, n, c, p, st in data]
