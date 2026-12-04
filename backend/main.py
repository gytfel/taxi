"""Private development API. All payment and driver operations are simulations."""
import json
from urllib.request import urlopen
import hashlib
import re
import time
import math
import os
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field, model_validator
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, HTMLResponse
from sqlalchemy import func
from threading import Lock
from collections import deque
from fastapi import Request
from sqlalchemy import String, Integer, Float, ForeignKey, BigInteger, create_engine, select, update, delete, UniqueConstraint
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker, relationship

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

class Point(BaseModel):
    name: str = Field(min_length=1,max_length=400)
    latitude: float = Field(ge=-90,le=90,allow_inf_nan=False)
    longitude: float = Field(ge=-180,le=180,allow_inf_nan=False)

class RideInput(BaseModel):
    from_id: int | None = Field(default=None,ge=0,le=4,strict=True)
    to_id: int | None = Field(default=None,ge=0,le=4,strict=True)
    pickup: Point | None = None
    destination: Point | None = None
    tariff: int = Field(ge=0, le=2, strict=True)
    coin: Literal["USDT","USDC","TON"] = "USDT"

    @model_validator(mode="after")
    def validate_route(self):
        legacy=self.from_id is not None and self.to_id is not None and self.pickup is None and self.destination is None
        custom=self.from_id is None and self.to_id is None and self.pickup is not None and self.destination is not None
        if not (legacy or custom):
            raise ValueError("Provide two points or two demo IDs")
        return self

class OrderInput(RideInput):
    request_id: UUID
    quote_id: UUID | None = None
    dispatch: bool = False

class Transition(BaseModel):
    expected_step: int = Field(ge=0, le=3, strict=True)
    action: Literal["advance","cancel"]

def demo_point(i):
    n,lat,lon=PLACES[i]
    return Point(name=n,latitude=lat,longitude=lon)

def route_points(data):
    return (data.pickup,data.destination) if data.pickup is not None else (demo_point(data.from_id),demo_point(data.to_id))

def quote(data: RideInput):
    p,d=route_points(data)
    lat1,lon1=p.latitude,p.longitude
    lat2,lon2=d.latitude,d.longitude
    a,b = map(math.radians, [lat1,lat2])
    h = math.sin((b-a)/2)**2 + math.cos(a)*math.cos(b)*math.sin(math.radians(lon2-lon1)/2)**2
    direct=6371*2*math.asin(math.sqrt(min(1,h)))
    if direct<0.02 or direct>150:
        raise HTTPException(422,"Trip must be between 20 m and 150 km straight-line distance (demo)")
    km = max(1.0, rnd(direct*1.3*10)/10)
    return fare(data,km,max(5,rnd(km*3+4)))

def fare(data,km,minutes):
    name,base,rate = TARIFFS[data.tariff]
    rub = rnd(base+rate*km)
    fee = rnd(rub*0.1)
    return dict(km=km, minutes=minutes, rub=rub, fee=fee,
                driver=rub-fee, crypto=f"{rub/FX[data.coin]:.4f}", coin=data.coin)

def route_osrm(base,p,d):
    if not base:
        raise HTTPException(503,"Road routing is not configured")
    path=f"/route/v1/driving/{p.longitude:.6f},{p.latitude:.6f};{d.longitude:.6f},{d.latitude:.6f}?overview=full&geometries=geojson&steps=false"
    try:
        with urlopen(base.rstrip("/")+path,timeout=8) as response:
            raw=json.loads(response.read(2_000_001))
        r=raw["routes"][0]
        if raw["code"]!="Ok":
            raise ValueError()
        km=float(r["distance"])/1000
        minutes=max(1,math.ceil(float(r["duration"])/60))
        coords=r["geometry"]["coordinates"]
        if not math.isfinite(km) or not 0<km<=500 or not 1<=minutes<=1440 or not 2<=len(coords)<=25000:
            raise ValueError()
        geometry=[]
        for lon,lat in coords:
            if not -90<=lat<=90 or not -180<=lon<=180:
                raise ValueError()
            geometry.append({"latitude":lat,"longitude":lon})
        return km,minutes,geometry
    except Exception:
        raise HTTPException(503,"Road route unavailable; retry or use explicit demo estimate")

class Base(DeclarativeBase):
    pass

class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    name: Mapped[str] = mapped_column(String(80))
    role: Mapped[str] = mapped_column(String(12))
    password_hash: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[str] = mapped_column(String(40))

class AuthSession(Base):
    __tablename__ = "auth_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    expires_at: Mapped[int] = mapped_column(BigInteger)

class LoginInput(BaseModel):
    email: str = Field(min_length=3,max_length=254)
    password: str = Field(min_length=1,max_length=128)

class RegisterInput(LoginInput):
    password: str = Field(min_length=12,max_length=128)
    name: str = Field(min_length=1,max_length=80)
    role: Literal["passenger","driver"] = "passenger"

def normalized_email(value):
    email=value.strip().lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)+",email):
        raise HTTPException(422,"Invalid email")
    return email

def password_hash(password,salt=None):
    salt=salt or secrets.token_bytes(16)
    digest=hashlib.scrypt(password.encode(),salt=salt,n=32768,r=8,p=1,maxmem=64*1024*1024,dklen=32)
    return salt.hex()+":"+digest.hex()

def verify_password(password,encoded):
    try:
        return secrets.compare_digest(password_hash(password,bytes.fromhex(encoded.split(":")[0])),encoded)
    except ValueError:
        return False

def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()

def public_user(u):
    return {"id":u.id,"email":u.email,"name":u.name,"role":u.role,"driver_verified":False}

class Order(Base):
    # Legacy demo orders have no owner and are deliberately never exposed.
    __tablename__ = "orders_v3"
    __table_args__ = (UniqueConstraint("owner_id","request_id"),)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"),index=True)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    request_id: Mapped[str] = mapped_column(String(36))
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
    dispatch_info: Mapped["Dispatch | None"] = relationship(uselist=False,cascade="all, delete-orphan")
    road: Mapped["RideRoute | None"] = relationship(uselist=False,cascade="all, delete-orphan")
    points: Mapped["OrderPoints | None"] = relationship(uselist=False,cascade="all, delete-orphan")

class OrderPoints(Base):
    __tablename__ = "order_points_v5"
    order_id: Mapped[str] = mapped_column(ForeignKey("orders_v3.id"),primary_key=True)
    pickup_name: Mapped[str] = mapped_column(String(400))
    pickup_lat: Mapped[float] = mapped_column(Float)
    pickup_lon: Mapped[float] = mapped_column(Float)
    destination_name: Mapped[str] = mapped_column(String(400))
    destination_lat: Mapped[float] = mapped_column(Float)
    destination_lon: Mapped[float] = mapped_column(Float)

class RouteQuote(Base):
    __tablename__="route_quotes_v6"
    id: Mapped[str]=mapped_column(String(36),primary_key=True)
    owner_id: Mapped[str]=mapped_column(ForeignKey("users.id"),index=True)
    request_json: Mapped[str]=mapped_column(String)
    result_json: Mapped[str]=mapped_column(String)
    expires_at: Mapped[int]=mapped_column(BigInteger,index=True)

class DriverPosition(Base):
    __tablename__="driver_positions_v7"
    driver_id: Mapped[str]=mapped_column(ForeignKey("users.id"),primary_key=True)
    latitude: Mapped[float]=mapped_column(Float)
    longitude: Mapped[float]=mapped_column(Float)
    updated: Mapped[int]=mapped_column(BigInteger,index=True)
    online: Mapped[int]=mapped_column(Integer,default=0)

class Dispatch(Base):
    __tablename__="dispatch_v7"
    order_id: Mapped[str]=mapped_column(ForeignKey("orders_v3.id"),primary_key=True)
    driver_id: Mapped[str | None]=mapped_column(ForeignKey("users.id"),nullable=True,index=True)
    active_driver: Mapped[str | None]=mapped_column(String(36),unique=True,nullable=True)

class DriverFix(BaseModel):
    latitude: float=Field(ge=-90,le=90,allow_inf_nan=False)
    longitude: float=Field(ge=-180,le=180,allow_inf_nan=False)

def distance_km(a,b,c,d):
    x,y=map(math.radians,[a,c])
    h=math.sin((y-x)/2)**2+math.cos(x)*math.cos(y)*math.sin(math.radians(d-b)/2)**2
    return 6371*2*math.asin(math.sqrt(min(1,h)))

class RideRoute(Base):
    __tablename__="ride_routes_v6"
    order_id: Mapped[str]=mapped_column(ForeignKey("orders_v3.id"),primary_key=True)
    result_json: Mapped[str]=mapped_column(String)

def route_signature(data):
    p,d=route_points(data)
    return json.dumps([p.model_dump(),d.model_dump(),data.tariff,data.coin],sort_keys=True,ensure_ascii=False)

def stored_points(o):
    if o.points is None:
        return demo_point(o.from_id),demo_point(o.to_id)
    p=o.points
    return (Point(name=p.pickup_name,latitude=p.pickup_lat,longitude=p.pickup_lon),
            Point(name=p.destination_name,latitude=p.destination_lat,longitude=p.destination_lon))

def serialize(o):
    p,d=stored_points(o)
    return {"id":o.id,"request_id":o.request_id,"from":p.name,
            "to":d.name,"from_id":o.from_id if o.from_id>=0 else None,"to_id":o.to_id if o.to_id>=0 else None,
            "pickup":p.model_dump(),"destination":d.model_dump(),
            "route":json.loads(o.road.result_json) if o.road else None,
            "dispatch":o.dispatch_info is not None,
            "tariff":TARIFFS[o.tariff_id][0],"tariff_id":o.tariff_id,
            "coin":o.coin,"km":o.km,"minutes":o.minutes,"rub":o.rub,
            "fee":o.fee,"driver":o.driver,"crypto":o.crypto,"step":o.step,
            "status":o.status,"created_at":o.created_at,"updated_at":o.updated_at,
            "payment_status":"simulated_void" if o.status=="cancelled" else "simulated",
            "payout_status":"simulated_completed" if o.status=="completed" else "not_paid",
            "demo":True}

def create_app(database_url=None, demo_key=None, router=None):
    router=router or (lambda p,d: route_osrm(os.getenv('OSRM_URL',''),p,d))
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

    app = FastAPI(title="CryptoRide development API", version="0.8.0", lifespan=lifespan)

    def authorized(x_demo_key: str = Header(default="")):
        if not key or not secrets.compare_digest(x_demo_key.encode(),key.encode()):
            raise HTTPException(401,"Invalid demo key")

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return JSONResponse(status_code=422,content={"detail":"Invalid request fields"})

    # Local, per-process throttling; production needs shared limits at the gateway.
    attempts = {}
    rate_lock = Lock()

    def auth_limit(request: Request):
        now=time.monotonic()
        ip=request.client.host if request.client else "unknown"
        with rate_lock:
            for k,q in list(attempts.items()):
                while q and q[0]<=now-60:
                    q.popleft()
                if not q:
                    del attempts[k]
            if ip not in attempts and len(attempts)>=2048:
                raise HTTPException(429,"Try again later")
            q=attempts.setdefault(ip,deque())
            if len(q)>=20:
                raise HTTPException(429,"Too many requests; try again in one minute")
            q.append(now)

    # The demo key is an environment gate, not a user credential.
    def current_user(authorization: str = Header(default="")):
        scheme,_,token=authorization.partition(" ")
        if scheme.lower()!="bearer" or not 30<=len(token)<=128:
            raise HTTPException(401,"Authentication required")
        with Session() as s:
            auth=s.get(AuthSession,token_hash(token))
            if auth is None or auth.expires_at<=int(time.time()):
                raise HTTPException(401,"Session expired or invalid")
            u=s.get(User,auth.user_id)
            if u is None:
                raise HTTPException(401,"Authentication required")
            return u

    def passenger(u: User = Depends(current_user)):
        if u.role!="passenger":
            raise HTTPException(403,"Passenger account required")
        return u

    def driver_user(u: User=Depends(current_user)):
        if u.role!="driver":
            raise HTTPException(403,"Driver account required")
        return u

    def driver_position(s,o):
        if not o.dispatch_info or not o.dispatch_info.driver_id or o.status not in ("assigned","in_progress"):
            return None
        pos=s.get(DriverPosition,o.dispatch_info.driver_id)
        if pos is None or not pos.online or pos.updated<int(time.time())-45:
            return None
        return {"latitude":pos.latitude,"longitude":pos.longitude,"updated_at":pos.updated}

    def order_view(s,o):
        info=serialize(o)
        info["driver_position"]=driver_position(s,o)
        if o.dispatch_info and o.dispatch_info.driver_id:
            u=s.get(User,o.dispatch_info.driver_id)
            info["driver_name"]=u.name if u else "Driver"
        return info

    @app.post("/v1/driver/position",dependencies=[Depends(authorized)])
    def position(data: DriverFix,u: User=Depends(driver_user)):
        with Session() as s:
            pos=s.get(DriverPosition,u.id)
            if pos is None:
                pos=DriverPosition(driver_id=u.id)
                s.add(pos)
            pos.latitude,pos.longitude,pos.updated,pos.online=data.latitude,data.longitude,int(time.time()),1
            try:
                s.commit()
            except IntegrityError:
                s.rollback()
                raise HTTPException(409,"Retry position update")
            return {"ok":True}

    @app.post("/v1/driver/offline",dependencies=[Depends(authorized)])
    def offline(u: User=Depends(driver_user)):
        with Session() as s:
            s.execute(update(DriverPosition).where(DriverPosition.driver_id==u.id).values(online=0))
            s.commit()
        return {"ok":True}

    @app.get("/v1/driver/current",dependencies=[Depends(authorized)])
    def driver_current(u: User=Depends(driver_user)):
        with Session() as s:
            row=s.scalar(select(Dispatch).where(Dispatch.active_driver==u.id))
            return order_view(s,s.get(Order,row.order_id)) if row else None

    @app.post("/v1/driver/match",dependencies=[Depends(authorized)])
    def match(u: User=Depends(driver_user)):
        # Opt-in automatic dispatch, restricted to fresh online demo drivers.
        with Session() as s:
            row=s.scalar(select(Dispatch).where(Dispatch.active_driver==u.id))
            if row:
                return order_view(s,s.get(Order,row.order_id))
            fresh=int(time.time())-45
            pos=s.get(DriverPosition,u.id)
            if not pos or not pos.online or pos.updated<fresh:
                raise HTTPException(409,"Fresh online position required")
            occupied=select(Dispatch.active_driver).where(Dispatch.active_driver.is_not(None))
            drivers=list(s.scalars(select(DriverPosition).where(DriverPosition.online==1,DriverPosition.updated>=fresh,DriverPosition.driver_id.not_in(occupied))))
            orders=list(s.scalars(select(Order).join(Dispatch).where(Order.status=="searching",Dispatch.driver_id.is_(None)).order_by(Order.created_at).limit(100)))
            for o in orders:
                p,_=stored_points(o)
                candidates=sorted((distance_km(p.latitude,p.longitude,d.latitude,d.longitude),d.driver_id) for d in drivers)
                if not candidates or candidates[0][0]>10 or candidates[0][1]!=u.id:
                    continue
                try:
                    changed=s.execute(update(Order).where(Order.id==o.id,Order.status=="searching",Order.step==0).values(status="assigned",step=1,updated_at=utcnow()))
                    if changed.rowcount!=1:
                        s.rollback()
                        return None
                    changed=s.execute(update(Dispatch).where(Dispatch.order_id==o.id,Dispatch.driver_id.is_(None)).values(driver_id=u.id,active_driver=u.id))
                    if changed.rowcount!=1:
                        s.rollback()
                        return None
                    s.commit()
                    s.refresh(o)
                    return order_view(s,o)
                except IntegrityError:
                    s.rollback()
                    return None
            return None

    @app.post("/v1/driver/orders/{order_id}/transition",dependencies=[Depends(authorized)])
    def driver_transition(order_id: UUID,data: Transition,u: User=Depends(driver_user)):
        with Session() as s:
            o=s.get(Order,str(order_id))
            if not o or not o.dispatch_info or o.dispatch_info.active_driver!=u.id:
                raise HTTPException(404,"Order not found")
            if data.action!="advance" or o.step not in (1,2) or o.step!=data.expected_step:
                raise HTTPException(409,"Invalid transition")
            step=o.step+1
            result=s.execute(update(Order).where(Order.id==o.id,Order.step==o.step,Order.status==o.status).values(step=step,status=STATES[step],updated_at=utcnow()))
            if result.rowcount!=1:
                s.rollback()
                raise HTTPException(409,"Order changed")
            if step==3:
                o.dispatch_info.active_driver=None
            s.commit()
            s.refresh(o)
            return order_view(s,o)

    @app.get("/v1/driver/history",dependencies=[Depends(authorized)])
    def driver_history(u: User=Depends(driver_user)):
        with Session() as s:
            rows=s.scalars(select(Order).join(Dispatch).where(Dispatch.driver_id==u.id,Order.status=="completed").order_by(Order.created_at.desc()).limit(100))
            return [order_view(s,o) for o in rows]

    def new_session(s,u):
        token=secrets.token_urlsafe(32)
        expiry=int(time.time())+7*24*3600
        s.execute(delete(AuthSession).where(AuthSession.expires_at<=int(time.time())))
        s.add(AuthSession(token_hash=token_hash(token),user_id=u.id,expires_at=expiry))
        s.commit()
        return {"access_token":token,"token_type":"bearer","expires_at":expiry,"user":public_user(u)}

    @app.post("/v1/auth/register",dependencies=[Depends(authorized),Depends(auth_limit)],status_code=201)
    def register(data: RegisterInput):
        email=normalized_email(data.email)
        name=data.name.strip()
        if not name:
            raise HTTPException(422,"Name required")
        with Session() as s:
            u=User(id=str(uuid4()),email=email,name=name,role=data.role,
                   password_hash=password_hash(data.password),created_at=utcnow())
            s.add(u)
            try:
                s.flush()
            except IntegrityError:
                s.rollback()
                raise HTTPException(409,"Account already exists")
            return new_session(s,u)

    @app.post("/v1/auth/login",dependencies=[Depends(authorized),Depends(auth_limit)])
    def login(data: LoginInput):
        email=normalized_email(data.email)
        with Session() as s:
            u=s.scalar(select(User).where(User.email==email))
            fallback="00"*16+":"+"00"*32
            valid=verify_password(data.password,u.password_hash if u else fallback)
            if u is None or not valid:
                raise HTTPException(401,"Invalid email or password")
            return new_session(s,u)

    @app.get("/v1/auth/me",dependencies=[Depends(authorized)])
    def me(u: User=Depends(current_user)):
        return public_user(u)

    @app.post("/v1/auth/logout",dependencies=[Depends(authorized)])
    def logout(authorization: str=Header(default=""),u: User=Depends(current_user)):
        with Session() as s:
            s.execute(delete(AuthSession).where(AuthSession.token_hash==token_hash(authorization.partition(" ")[2])))
            if u.role=="driver":
                s.execute(update(DriverPosition).where(DriverPosition.driver_id==u.id).values(online=0))
            s.commit()
        return {"ok":True}

    def admin_guard(authorization: str=Header(default="")):
        admin_key=os.getenv("ADMIN_API_KEY","")
        if len(admin_key)<32:
            raise HTTPException(503,"Admin is disabled")
        scheme,_,token=authorization.partition(" ")
        if scheme.lower()!="bearer" or not secrets.compare_digest(token.encode(),admin_key.encode()):
            raise HTTPException(401,"Invalid admin credential")

    @app.get("/admin",response_class=HTMLResponse)
    def admin_page():
        return HTMLResponse("""<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>CryptoRide Admin DEMO</title><style>body{font:16px system-ui;max-width:900px;margin:32px auto;padding:16px}input,button{padding:10px;font:inherit}pre{white-space:pre-wrap}table{width:100%;border-collapse:collapse}td,th{padding:9px;border-bottom:1px solid #ccc;text-align:left}</style><h1>CryptoRide — админ-панель DEMO</h1><p>Только чтение. Введите отдельный локальный ключ администратора.</p><input id="key" type="password" placeholder="ADMIN_API_KEY" autocomplete="off"><button id="load">Обновить</button><pre id="stats"></pre><table><thead><tr><th>Заказ</th><th>Статус</th><th>Тариф</th><th>Сумма RUB</th><th>Дата UTC</th></tr></thead><tbody id="rows"></tbody></table><script>
document.getElementById('load').onclick=async()=>{const stats=document.getElementById('stats'),rows=document.getElementById('rows');rows.replaceChildren();try{const r=await fetch('/v1/admin/overview',{headers:{Authorization:'Bearer '+document.getElementById('key').value},cache:'no-store'});if(!r.ok)throw Error('HTTP '+r.status);const d=await r.json();stats.textContent='Пассажиры: '+d.passengers+'\\nВодители: '+d.drivers+'\\nВодители на линии: '+d.online_drivers+'\\nСтатусы: '+JSON.stringify(d.status_counts)+'\\nДемо-оборот: '+d.demo_turnover_rub+' RUB\\nДемо-комиссия: '+d.demo_fee_rub+' RUB';for(const o of d.orders){const tr=document.createElement('tr');for(const v of [o.id,o.status,o.tariff,o.rub,o.created_at]){const td=document.createElement('td');td.textContent=v;tr.appendChild(td)}rows.appendChild(tr)}}catch(e){stats.textContent=e.message}};
</script></html>""",headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff","Content-Security-Policy":"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'"})

    @app.get("/v1/admin/overview",dependencies=[Depends(admin_guard)])
    def admin_overview():
        with Session() as s:
            counts=dict(s.execute(select(Order.status,func.count()).group_by(Order.status)).all())
            total=s.execute(select(func.coalesce(func.sum(Order.rub),0),func.coalesce(func.sum(Order.fee),0)).where(Order.status=="completed")).one()
            rows=s.scalars(select(Order).order_by(Order.created_at.desc()).limit(100))
            return {"passengers":s.scalar(select(func.count()).select_from(User).where(User.role=="passenger")),
                    "drivers":s.scalar(select(func.count()).select_from(User).where(User.role=="driver")),
                    "online_drivers":s.scalar(select(func.count()).select_from(DriverPosition).where(DriverPosition.online==1,DriverPosition.updated>=int(time.time())-45)),
                    "status_counts":counts,"demo_turnover_rub":total[0],"demo_fee_rub":total[1],
                    "orders":[{"id":o.id,"status":o.status,"tariff":TARIFFS[o.tariff_id][0],"rub":o.rub,"created_at":o.created_at} for o in rows],"demo":True}

    @app.get("/health")
    def health():
        return {"ok":True,"mode":"demo","version":"0.8.0"}

    @app.get("/v1/catalog",dependencies=[Depends(authorized)])
    def catalog():
        return {"places":[{"id":i,"name":p[0],"latitude":p[1],"longitude":p[2]} for i,p in enumerate(PLACES)],
                "tariffs":[{"id":i,"name":t[0],"base":t[1],"perKm":t[2]} for i,t in enumerate(TARIFFS)],
                "rates":FX,"demo":True}

    @app.post("/v1/quote",dependencies=[Depends(authorized)])
    def get_quote(data: RideInput):
        return {**quote(data),"demo":True}

    @app.post("/v1/road-quote",dependencies=[Depends(authorized),Depends(auth_limit)])
    def road_quote(data: RideInput,u: User=Depends(passenger)):
        quote(data) # validate geographical bounds
        km,minutes,geometry=router(*route_points(data))
        result={**fare(data,max(.1,rnd(km*10)/10),minutes),"geometry":geometry,"source":"osrm","demo":True}
        with Session() as s:
            s.execute(delete(RouteQuote).where(RouteQuote.expires_at<=int(time.time())))
            record=RouteQuote(id=str(uuid4()),owner_id=u.id,request_json=route_signature(data),result_json=json.dumps(result),expires_at=int(time.time())+600)
            s.add(record)
            s.commit()
            return {**result,"quote_id":record.id,"expires_at":record.expires_at}

    def existing(s,data,u):
        old = s.scalar(select(Order).where(Order.request_id==str(data.request_id),Order.owner_id==u.id))
        if old is not None and (stored_points(old),old.tariff_id,old.coin,old.dispatch_info is not None)!=(route_points(data),data.tariff,data.coin,data.dispatch):
            raise HTTPException(409,"Request ID already used with different parameters")
        return old

    @app.post("/v1/orders",dependencies=[Depends(authorized)],status_code=201)
    def create_order(data: OrderInput,u: User=Depends(passenger)):
        q = quote(data)
        with Session() as s:
            old=existing(s,data,u)
            if old is not None:
                return order_view(s,old)
            road=None
            if data.quote_id is not None:
                rec=s.get(RouteQuote,str(data.quote_id))
                if rec is None or rec.owner_id!=u.id or rec.expires_at<=int(time.time()) or rec.request_json!=route_signature(data):
                    raise HTTPException(409,"Road quote expired or does not match; recalculate")
                road=json.loads(rec.result_json)
                q={k:road[k] for k in ("km","minutes","rub","fee","driver","crypto","coin")}
            o=Order(owner_id=u.id,id=str(uuid4()),request_id=str(data.request_id),from_id=data.from_id if data.from_id is not None else -1,to_id=data.to_id if data.to_id is not None else -1,
                    tariff_id=data.tariff,step=0,status="searching",created_at=utcnow(),updated_at=utcnow(),**q)
            if data.pickup is not None:
                p,d=route_points(data)
                o.points=OrderPoints(pickup_name=p.name,pickup_lat=p.latitude,pickup_lon=p.longitude,destination_name=d.name,destination_lat=d.latitude,destination_lon=d.longitude)
            if road is not None:
                o.road=RideRoute(result_json=json.dumps(road))
            if data.dispatch:
                o.dispatch_info=Dispatch()
            s.add(o)
            try:
                s.commit()
            except IntegrityError:
                s.rollback()
                old=existing(s,data,u)
                if old is not None:
                    return order_view(s,old)
                raise
            return order_view(s,o)

    @app.get("/v1/orders",dependencies=[Depends(authorized)])
    def list_orders(limit: int=20,u: User=Depends(passenger)):
        if not 1<=limit<=100:
            raise HTTPException(422,"Limit must be 1..100")
        with Session() as s:
            return [order_view(s,o) for o in s.scalars(select(Order).where(Order.owner_id==u.id).order_by(Order.created_at.desc()).limit(limit))]

    @app.get("/v1/orders/{order_id}",dependencies=[Depends(authorized)])
    def get_order(order_id: UUID,u: User=Depends(passenger)):
        with Session() as s:
            o=s.get(Order,str(order_id))
            if o is None or o.owner_id!=u.id:
                raise HTTPException(404,"Order not found")
            return order_view(s,o)

    @app.post("/v1/orders/{order_id}/transition",dependencies=[Depends(authorized)])
    def transition(order_id: UUID,data: Transition,u: User=Depends(passenger)):
        with Session() as s:
            o=s.get(Order,str(order_id))
            if o is None or o.owner_id!=u.id:
                raise HTTPException(404,"Order not found")
            if o.step!=data.expected_step or o.status not in STATES[:3]:
                raise HTTPException(409,"Order status changed; reload it")
            if o.dispatch_info and data.action=="advance":
                raise HTTPException(403,"Only the assigned driver can advance this order")
            if data.action=="cancel":
                if o.step>1:
                    raise HTTPException(409,"Cannot cancel a started ride")
                next_step,status=o.step,"cancelled"
            else:
                next_step=o.step+1
                status=STATES[next_step]
            result=s.execute(update(Order).where(Order.id==o.id,Order.owner_id==u.id,Order.step==data.expected_step,
                        Order.status==o.status).values(step=next_step,status=status,updated_at=utcnow()))
            if result.rowcount!=1:
                s.rollback()
                raise HTTPException(409,"Order status changed; reload it")
            if status=="cancelled" and o.dispatch_info:
                o.dispatch_info.active_driver=None
            s.commit()
            s.refresh(o)
            return order_view(s,o)

    return app

app = create_app()
