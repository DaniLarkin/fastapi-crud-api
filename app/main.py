"""Store API: users with JWT auth, product catalog (CRUD, search, pagination) and orders with stock control.

Run: uvicorn app.main:app --reload   ->  interactive docs at http://localhost:8000/docs
"""
from contextlib import asynccontextmanager
from decimal import Decimal

from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from . import schemas
from .database import Base, engine, get_db
from .models import Order, OrderItem, Product, User
from .security import admin_user, create_token, current_user, hash_password, verify_password



@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(engine)  # use Alembic migrations in a real deployment
    yield


app = FastAPI(title="Store API", version="1.0.0", lifespan=lifespan,
              description="Users, products and orders. Authenticate with /auth/login, then use the token.")


# ---------- auth ----------
@app.post("/auth/register", response_model=schemas.UserOut, status_code=201, tags=["auth"])
def register(data: schemas.UserCreate, db: Session = Depends(get_db)):
    if db.scalar(select(User).where(User.email == data.email.lower())):
        raise HTTPException(409, "Email already registered")
    first_user = db.scalar(select(func.count(User.id))) == 0
    user = User(email=data.email.lower(), name=data.name, password_hash=hash_password(data.password),
                is_admin=first_user)  # the first account becomes the admin
    db.add(user)
    db.commit()
    return user


@app.post("/auth/login", response_model=schemas.Token, tags=["auth"])
def login(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == form.username.lower()))
    if not user or not verify_password(form.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password")
    return {"access_token": create_token(user.id)}


@app.get("/auth/me", response_model=schemas.UserOut, tags=["auth"])
def me(user: User = Depends(current_user)):
    return user


# ---------- products ----------
def get_product(db: Session, product_id: int) -> Product:
    product = db.get(Product, product_id)
    if product is None or not product.active:
        raise HTTPException(404, "Product not found")
    return product


@app.get("/products", response_model=schemas.Page, tags=["products"])
def list_products(db: Session = Depends(get_db), q: str | None = None, category: str | None = None,
                  min_price: Decimal | None = None, max_price: Decimal | None = None, in_stock: bool = False,
                  sort: str = Query("name", pattern="^-?(name|price|created_at)$"),
                  page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=100)):
    query = select(Product).where(Product.active)
    if q:
        query = query.where(or_(Product.name.ilike(f"%{q}%"), Product.sku.ilike(f"%{q}%")))
    if category:
        query = query.where(Product.category == category)
    if min_price is not None:
        query = query.where(Product.price >= min_price)
    if max_price is not None:
        query = query.where(Product.price <= max_price)
    if in_stock:
        query = query.where(Product.stock > 0)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    column = getattr(Product, sort.lstrip("-"))
    query = query.order_by(column.desc() if sort.startswith("-") else column, Product.id)
    items = db.scalars(query.offset((page - 1) * size).limit(size)).all()
    return {"items": items, "total": total, "page": page, "size": size}


@app.get("/products/{product_id}", response_model=schemas.ProductOut, tags=["products"])
def read_product(product_id: int, db: Session = Depends(get_db)):
    return get_product(db, product_id)


@app.post("/products", response_model=schemas.ProductOut, status_code=201, tags=["products"])
def create_product(data: schemas.ProductIn, db: Session = Depends(get_db), _: User = Depends(admin_user)):
    if db.scalar(select(Product).where(Product.sku == data.sku)):
        raise HTTPException(409, "SKU already exists")
    product = Product(**data.model_dump())
    db.add(product)
    db.commit()
    return product


@app.patch("/products/{product_id}", response_model=schemas.ProductOut, tags=["products"])
def update_product(product_id: int, data: schemas.ProductUpdate, db: Session = Depends(get_db),
                   _: User = Depends(admin_user)):
    product = get_product(db, product_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(product, key, value)
    db.commit()
    return product


@app.delete("/products/{product_id}", status_code=204, tags=["products"])
def delete_product(product_id: int, db: Session = Depends(get_db), _: User = Depends(admin_user)):
    get_product(db, product_id).active = False  # soft delete: keeps order history intact
    db.commit()


# ---------- orders ----------
@app.post("/orders", response_model=schemas.OrderOut, status_code=201, tags=["orders"])
def place_order(data: schemas.OrderIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    quantities: dict[int, int] = {}
    for item in data.items:
        quantities[item.product_id] = quantities.get(item.product_id, 0) + item.quantity
    order = Order(user_id=user.id, total=Decimal("0"))
    for product_id, qty in quantities.items():
        product = get_product(db, product_id)
        if product.stock < qty:
            db.rollback()
            raise HTTPException(409, f"Not enough stock for {product.sku}: {product.stock} available")
        product.stock -= qty
        order.items.append(OrderItem(product_id=product.id, quantity=qty, unit_price=product.price))
        order.total += product.price * qty
    db.add(order)
    db.commit()
    return order


@app.get("/orders", response_model=list[schemas.OrderOut], tags=["orders"])
def my_orders(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return db.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.id.desc())).all()


@app.post("/orders/{order_id}/cancel", response_model=schemas.OrderOut, tags=["orders"])
def cancel_order(order_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    order = db.get(Order, order_id)
    if order is None or (order.user_id != user.id and not user.is_admin):
        raise HTTPException(404, "Order not found")  # don't reveal other users' orders
    if order.status == "cancelled":
        raise HTTPException(409, "Order already cancelled")
    for item in order.items:
        item.product.stock += item.quantity  # give the stock back
    order.status = "cancelled"
    db.commit()
    return order


@app.get("/health", tags=["system"])
def health():
    return {"status": "ok"}
