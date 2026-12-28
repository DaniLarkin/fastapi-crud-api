import pytest

from tests.conftest import auth


# ---------- auth ----------
def test_register_login_and_me(client):
    headers = auth(client, "Ana@Example.com", name="Ana")
    me = client.get("/auth/me", headers=headers).json()
    assert me["email"] == "ana@example.com" and me["is_admin"] is True  # first user is admin


def test_second_user_is_not_admin(client, admin, customer):
    assert client.get("/auth/me", headers=customer).json()["is_admin"] is False


def test_duplicate_email(client, admin):
    r = client.post("/auth/register", json={"email": "admin@store.com", "name": "Another", "password": "Secret123!"})
    assert r.status_code == 409


@pytest.mark.parametrize("payload", [
    {"email": "not-an-email", "name": "Ana", "password": "Secret123!"},
    {"email": "a@b.com", "name": "Ana", "password": "short"},
    {"email": "a@b.com", "name": "", "password": "Secret123!"},
])
def test_register_validation(client, payload):
    assert client.post("/auth/register", json=payload).status_code == 422


def test_wrong_password(client, admin):
    r = client.post("/auth/login", data={"username": "admin@store.com", "password": "wrong-pass"})
    assert r.status_code == 401


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer not-a-token"}])
def test_protected_route_requires_valid_token(client, headers):
    assert client.get("/auth/me", headers=headers).status_code == 401


def test_expired_token(client, admin):
    from app.security import create_token
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {create_token(1, minutes=-1)}"}).status_code == 401


def test_password_is_hashed_not_stored(client, admin):
    from app.security import hash_password, verify_password
    stored = hash_password("Secret123!")
    assert "Secret123!" not in stored and verify_password("Secret123!", stored) and not verify_password("x", stored)


# ---------- products ----------
def test_only_admin_can_create_products(client, customer):
    r = client.post("/products", headers=customer, json={"sku": "X-1", "name": "X", "category": "c", "price": "1", "stock": 1})
    assert r.status_code == 403


@pytest.mark.parametrize("bad", [{"price": "0"}, {"price": "-5"}, {"stock": -1}, {"sku": "lower case"}, {"price": "1.999"}])
def test_product_validation(client, admin, bad):
    payload = {"sku": "OK-1", "name": "Ok", "category": "misc", "price": "10.00", "stock": 1} | bad
    assert client.post("/products", headers=admin, json=payload).status_code == 422


def test_duplicate_sku(client, admin, products):
    r = client.post("/products", headers=admin, json={"sku": "MUG-01", "name": "Other", "category": "misc", "price": "1", "stock": 1})
    assert r.status_code == 409


def test_list_search_filter_sort_paginate(client, products):
    assert client.get("/products").json()["total"] == 4
    assert [p["sku"] for p in client.get("/products", params={"category": "electronics"}).json()["items"]] == ["KEY-01", "MOU-01"]
    assert [p["sku"] for p in client.get("/products", params={"q": "lamp"}).json()["items"]] == ["LMP-01"]
    assert client.get("/products", params={"in_stock": True}).json()["total"] == 3
    assert [p["sku"] for p in client.get("/products", params={"min_price": 20, "max_price": 50}).json()["items"]] == ["LMP-01", "MOU-01"]
    assert client.get("/products", params={"sort": "-price"}).json()["items"][0]["sku"] == "KEY-01"
    page2 = client.get("/products", params={"size": 3, "page": 2}).json()
    assert len(page2["items"]) == 1 and page2["total"] == 4


def test_update_and_soft_delete(client, admin, products):
    pid = products[0]["id"]
    assert client.patch(f"/products/{pid}", headers=admin, json={"price": "15.00"}).json()["price"] == "15.00"
    assert client.delete(f"/products/{pid}", headers=admin).status_code == 204
    assert client.get(f"/products/{pid}").status_code == 404
    assert client.get("/products").json()["total"] == 3


# ---------- orders ----------
def test_place_order_reduces_stock_and_computes_total(client, customer, products):
    mug, keyboard = products[0], products[1]
    r = client.post("/orders", headers=customer, json={"items": [
        {"product_id": mug["id"], "quantity": 2}, {"product_id": keyboard["id"], "quantity": 1}]})
    assert r.status_code == 201 and r.json()["total"] == "145.00"
    assert client.get(f"/products/{mug['id']}").json()["stock"] == 8


def test_cannot_oversell(client, customer, products):
    keyboard = products[1]
    r = client.post("/orders", headers=customer, json={"items": [{"product_id": keyboard["id"], "quantity": 4}]})
    assert r.status_code == 409 and "Not enough stock" in r.json()["detail"]
    assert client.get(f"/products/{keyboard['id']}").json()["stock"] == 3


def test_failed_order_does_not_change_any_stock(client, customer, products):
    mug, mouse = products[0], products[2]  # mouse has 0 stock
    client.post("/orders", headers=customer, json={"items": [{"product_id": mug["id"], "quantity": 1},
                                                            {"product_id": mouse["id"], "quantity": 1}]})
    assert client.get(f"/products/{mug['id']}").json()["stock"] == 10


def test_same_product_twice_in_one_order_is_merged(client, customer, products):
    keyboard = products[1]
    r = client.post("/orders", headers=customer, json={"items": [
        {"product_id": keyboard["id"], "quantity": 2}, {"product_id": keyboard["id"], "quantity": 2}]})
    assert r.status_code == 409  # 4 > 3 in stock, even though each line alone fits


def test_cancel_returns_stock(client, customer, products):
    mug = products[0]
    order = client.post("/orders", headers=customer, json={"items": [{"product_id": mug["id"], "quantity": 3}]}).json()
    assert client.post(f"/orders/{order['id']}/cancel", headers=customer).json()["status"] == "cancelled"
    assert client.get(f"/products/{mug['id']}").json()["stock"] == 10
    assert client.post(f"/orders/{order['id']}/cancel", headers=customer).status_code == 409


def test_users_cannot_see_or_cancel_others_orders(client, customer, products):
    order = client.post("/orders", headers=customer, json={"items": [{"product_id": products[0]["id"], "quantity": 1}]}).json()
    other = auth(client, "other@store.com")
    assert client.get("/orders", headers=other).json() == []
    assert client.post(f"/orders/{order['id']}/cancel", headers=other).status_code == 404


def test_order_validation(client, customer, products):
    assert client.post("/orders", headers=customer, json={"items": []}).status_code == 422
    assert client.post("/orders", headers=customer, json={"items": [{"product_id": products[0]["id"], "quantity": 0}]}).status_code == 422
    assert client.post("/orders", headers=customer, json={"items": [{"product_id": 999, "quantity": 1}]}).status_code == 404


def test_openapi_docs_available(client):
    assert client.get("/openapi.json").json()["info"]["title"] == "Store API"
