"""Private development API. All payment and driver operations are simulations."""
import math
import os
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import String, Integer, Float, create_engine, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

PLACES = [
    ("Красная площадь", 55.7539, 37.6204),
    ("Парк Горького", 55.7297, 37.6037),
    ("Москва-Сити", 55.7496, 37.5378),
    ("Киевский вокзал", 55.7435, 37.5674),
    ("ВДНХ", 55.8297, 37.6324),
]
TARIFFS = [("Эконом",149,32), ("Комфорт",229,45), ("Бизнес",399,70)]
FX = {"USDT":90,"USDC":90,"TON":270}
STATES = ["searching","assigned","in_progress","completed"]
def utcnow():
    return datetime.now(timezone.utc).isoformat()
def rnd(x):
    return math.floor(x + 0.5)

class RideInput(BaseModel):
    from_id: int = Field(ge=0, le=4, strict=True)
    to_id: int = Field(ge=0, le=4, strict=True)
    tariff: int = Field(ge=0, le=2, strict=True)
    coin: Literal["USDT","USDC","TON"] = "USDT"

class OrderInput(RideInput):
    request_id: UUID

class Transition(BaseModel):
    expected_step: int = Field(ge=0, le=3, strict=True)
    action: Literal["advance","cancel"]

def quote(data: RideInput):
    if data.from_id == data.to_id:
        raise HTTPException(422, "Pickup and destination must differ")
    _, lat1, lon1 = PLACES[data.from_id]
    _, lat2, lon2 = PLACES[data.to_id]
    a,b = map(math.radians, [lat1,lat2])
    h = math.sin((b-a)/2)**2 + math.cos(a)*math.cos(b)*math.sin(math.radians(lon2-lon1)/2)**2
    km = max(1.0, rnd(6371*2*math.asin(math.sqrt(min(1,h)))*1.3*10)/10)
    name,base,rate = TARIFFS[data.tariff]
    rub = rnd(base+rate*km)
    fee = rnd(rub*0.1)
    return dict(km=km, minutes=max(5,rnd(km*3+4)), rub=rub, fee=fee,
                driver=rub-fee, crypto=f"{rub/FX[data.coin]:.4f}", coin=data.coin)

class Base(DeclarativeBase):
    pass

class Order(Base):
    __tablename__ = "orders"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    request_id: Mapped[str] = mapped_column(String(36), unique=True)
    from_id: Mapped[int] = mapped_column(Integer)
    to_id: Mapped[int] = mapped_column(Integer)
    tariff_id: Mapped[int] = mapped_column(Integer)
    coin: Mapped[str] = mapped_column(String(8))
    km: Mapped[float] = mapped_column(Float)
    minutes: Mapped[int] = mapped_column(Integer)
    rub: Mapped[int] = mapped_column(Integer)
    fee: Mapped[int] = mapped_column(Integer)
    driver: Mapped[int] = mapped_column(Integer)
    crypto: Mapped[str] = mapped_column(String(32))
    step: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="searching")
    created_at: Mapped[str] = mapped_column(String(40))
    updated_at: Mapped[str] = mapped_column(String(40))

def serialize(o):
    return {"id":o.id,"request_id":o.request_id,"from":PLACES[o.from_id][0],
            "to":PLACES[o.to_id][0],"from_id":o.from_id,"to_id":o.to_id,
            "tariff":TARIFFS[o.tariff_id][0],"tariff_id":o.tariff_id,
            "coin":o.coin,"km":o.km,"minutes":o.minutes,"rub":o.rub,
            "fee":o.fee,"driver":o.driver,"crypto":o.crypto,"step":o.step,
            "status":o.status,"created_at":o.created_at,"updated_at":o.updated_at,
            "payment_status":"simulated_void" if o.status=="cancelled" else "simulated",
            "payout_status":"simulated_completed" if o.status=="completed" else "not_paid",
            "demo":True}

def create_app(database_url=None, demo_key=None):
    url = database_url or os.getenv("DATABASE_URL","sqlite:///./taxi.db")
    key = demo_key if demo_key is not None else os.getenv("DEMO_API_KEY","")
    kwargs = {"connect_args":{"check_same_thread":False}} if url.startswith("sqlite") else {}
    engine = create_engine(url, **kwargs)
    Session = sessionmaker(bind=engine, expire_on_commit=False)

    @asynccontextmanager
    async def lifespan(app):
        if len(key)<16:
            raise RuntimeError("Set DEMO_API_KEY to a random secret of at least 16 characters")
        Base.metadata.create_all(engine)
        yield
        engine.dispose()

    app = FastAPI(title="CryptoRide development API", version="0.2.0", lifespan=lifespan)

    def authorized(x_demo_key: str = Header(default="")):
        if not key or not secrets.compare_digest(x_demo_key.encode(),key.encode()):
            raise HTTPException(401,"Invalid demo key")

    @app.get("/health")
    def health():
        return {"ok":True,"mode":"demo","version":"0.2.0"}

    @app.get("/v1/catalog",dependencies=[Depends(authorized)])
    def catalog():
        return {"places":[{"id":i,"name":p[0],"latitude":p[1],"longitude":p[2]} for i,p in enumerate(PLACES)],
                "tariffs":[{"id":i,"name":t[0],"base":t[1],"perKm":t[2]} for i,t in enumerate(TARIFFS)],
                "rates":FX,"demo":True}

    @app.post("/v1/quote",dependencies=[Depends(authorized)])
    def get_quote(data: RideInput):
        return {**quote(data),"demo":True}

    def existing(s,data):
        old = s.scalar(select(Order).where(Order.request_id==str(data.request_id)))
        if old is not None and (old.from_id,old.to_id,old.tariff_id,old.coin)!=(data.from_id,data.to_id,data.tariff,data.coin):
            raise HTTPException(409,"Request ID already used with different parameters")
        return old

    @app.post("/v1/orders",dependencies=[Depends(authorized)],status_code=201)
    def create_order(data: OrderInput):
        q = quote(data)
        with Session() as s:
            old=existing(s,data)
            if old is not None:
                return serialize(old)
            o=Order(id=str(uuid4()),request_id=str(data.request_id),from_id=data.from_id,to_id=data.to_id,
                    tariff_id=data.tariff,step=0,status="searching",created_at=utcnow(),updated_at=utcnow(),**q)
            s.add(o)
            try:
                s.commit()
            except IntegrityError:
                s.rollback()
                old=existing(s,data)
                if old is not None:
                    return serialize(old)
                raise
            return serialize(o)

    @app.get("/v1/orders",dependencies=[Depends(authorized)])
    def list_orders(limit: int=20):
        if not 1<=limit<=100:
            raise HTTPException(422,"Limit must be 1..100")
        with Session() as s:
            return [serialize(o) for o in s.scalars(select(Order).order_by(Order.created_at.desc()).limit(limit))]

    @app.get("/v1/orders/{order_id}",dependencies=[Depends(authorized)])
    def get_order(order_id: UUID):
        with Session() as s:
            o=s.get(Order,str(order_id))
            if o is None:
                raise HTTPException(404,"Order not found")
            return serialize(o)

    @app.post("/v1/orders/{order_id}/transition",dependencies=[Depends(authorized)])
    def transition(order_id: UUID,data: Transition):
        with Session() as s:
            o=s.get(Order,str(order_id))
            if o is None:
                raise HTTPException(404,"Order not found")
            if o.step!=data.expected_step or o.status not in STATES[:3]:
                raise HTTPException(409,"Order status changed; reload it")
            if data.action=="cancel":
                if o.step>1:
                    raise HTTPException(409,"Cannot cancel a started ride")
                next_step,status=o.step,"cancelled"
            else:
                next_step=o.step+1
                status=STATES[next_step]
            result=s.execute(update(Order).where(Order.id==o.id,Order.step==data.expected_step,
                        Order.status==o.status).values(step=next_step,status=status,updated_at=utcnow()))
            if result.rowcount!=1:
                s.rollback()
                raise HTTPException(409,"Order status changed; reload it")
            s.commit()
            s.refresh(o)
            return serialize(o)

    return app

app = create_app()
