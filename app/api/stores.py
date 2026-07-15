"""Реестр магазинов: список, CRUD, раскрытие пароля роутера.

Здесь живут правила роли line1, портированные из legacy-сайта:
  (а) вместо настоящего логина роутера ей показывается общий LINE1_LOGIN;
  (б) при раскрытии пароля ей отдаётся общий LINE1_PASSWORD, а не пароль магазина;
  (в) редактировать она может ровно 4 поля.
В legacy-сайте (в) держалось на disabled-инпутах в форме плюс проверке в обработчике;
косметика тут не защита, поэтому ограничение сделано серверно — выбором Pydantic-модели
по роли, а не доверием к списку полей от клиента.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import (
    CAN_EDIT_STORES,
    ROLE_LINE1,
    client_ip,
    csrf_guard,
    get_cipher,
    get_config,
)
from app.auth.security import require_role, require_user
from app.config import Settings
from app.crypto import CryptoError, PasswordCipher
from app.db import get_session
from app.models import LINE1_EDITABLE_FIELDS, Store, StoreDevice, User
from app.services import audit
from app.services.reports import dashboard_rows, store_history

router = APIRouter(prefix="/stores", tags=["stores"])


class StoreCreate(BaseModel):
    code: str
    name: str | None = None
    region: str
    gateway_ip: str | None = None
    mikrotik_dns: str | None = None
    anydesk_id: str | None = None
    login_mikrotik: str | None = None
    password: str | None = None
    isp: str | None = None
    login_internet: str | None = None
    sim_number: str | None = None
    lte_interface: str | None = "lte1"
    balance_provider: str | None = None


class StoreUpdateFull(BaseModel):
    """Полный набор полей — для admin и engineer."""

    name: str | None = None
    region: str | None = None
    gateway_ip: str | None = None
    mikrotik_dns: str | None = None
    anydesk_id: str | None = None
    login_mikrotik: str | None = None
    password: str | None = None  # пусто → не менять
    isp: str | None = None
    login_internet: str | None = None
    sim_number: str | None = None
    lte_interface: str | None = None
    balance_provider: str | None = None
    is_active: bool | None = None


class StoreUpdateLine1(BaseModel):
    """Ровно те 4 поля, что разрешены роли line1. Остальные ключи игнорируются."""

    anydesk_id: str | None = None
    isp: str | None = None
    login_internet: str | None = None
    sim_number: str | None = None


def _store_dict(store: Store, user: User, settings: Settings) -> dict:
    # line1 не должна видеть настоящий логин роутера ни на одной поверхности.
    login = settings.line1_login if user.role == ROLE_LINE1 else store.login_mikrotik
    return {
        "id": store.id,
        "code": store.code,
        "name": store.name,
        "region": store.region,
        "gateway_ip": store.gateway_ip,
        "mikrotik_dns": store.mikrotik_dns,
        "anydesk_id": store.anydesk_id,
        "login_mikrotik": login,
        "isp": store.isp,
        "login_internet": store.login_internet,
        "sim_number": store.sim_number,
        "lte_interface": store.lte_interface,
        "sim_operator": store.sim_operator,
        "balance_provider": store.balance_provider,
        "is_active": store.is_active,
        "updated_at": store.updated_at,
        "updated_by": store.updated_by,
    }


def _device_dict(device: StoreDevice) -> dict:
    status_row = device.ping_status
    return {
        "id": device.id,
        "kind": device.kind,
        "dns_name": device.dns_name,
        "ip_address": device.ip_address,
        "is_ping_target": device.is_ping_target,
        "needs_ip_review": device.needs_ip_review,
        "online": status_row.online if status_row else None,
        "checked_at": status_row.checked_at if status_row else None,
        "last_online_at": status_row.last_online_at if status_row else None,
    }


@router.get("")
async def list_stores(
    user: User = Depends(require_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_config),
) -> dict:
    """Весь реестр одним куском: ~400 строк, фильтры и сортировка — на клиенте."""
    rows = await dashboard_rows(session)
    return {
        "stores": [
            {
                **_store_dict(r.store, user, settings),
                "status": r.status,
                "balance": r.balance,
                "unit": r.unit,
                "checked_at": r.checked_at,
            }
            for r in rows
        ],
        "regions": sorted({r.store.region for r in rows if r.store.region}),
        "isps": sorted({r.store.isp for r in rows if r.store.isp}),
    }


@router.get("/{store_id}")
async def get_store(
    store_id: int,
    user: User = Depends(require_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_config),
) -> dict:
    store = (
        await session.execute(
            select(Store)
            .options(selectinload(Store.devices).selectinload(StoreDevice.ping_status))
            .where(Store.id == store_id)
        )
    ).scalar_one_or_none()
    if store is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Магазин не найден")
    snapshots = await store_history(session, store_id)
    return {
        "store": _store_dict(store, user, settings),
        "devices": [_device_dict(d) for d in store.devices],
        "snapshots": [
            {
                "checked_at": s.checked_at,
                "balance": s.balance,
                "unit": s.unit,
                "status": s.status,
            }
            for s in snapshots
        ],
    }


@router.post("", status_code=status.HTTP_201_CREATED, dependencies=[Depends(csrf_guard)])
async def create_store(
    body: StoreCreate,
    request: Request,
    user: User = Depends(require_role(*CAN_EDIT_STORES)),
    session: AsyncSession = Depends(get_session),
    cipher: PasswordCipher = Depends(get_cipher),
) -> dict:
    code = body.code.strip().upper()
    if not code:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Код магазина обязателен")
    exists = (await session.execute(select(Store).where(Store.code == code))).first()
    if exists:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Магазин {code} уже существует")

    store = Store(
        code=code,
        name=(body.name or code).strip(),
        region=body.region.strip(),
        gateway_ip=body.gateway_ip,
        mikrotik_dns=body.mikrotik_dns,
        anydesk_id=body.anydesk_id,
        login_mikrotik=body.login_mikrotik,
        password_encrypted=cipher.encrypt(body.password) if body.password else None,
        isp=body.isp,
        login_internet=body.login_internet,
        sim_number=body.sim_number,
        lte_interface=body.lte_interface or "lte1",
        balance_provider=body.balance_provider,
        updated_by=user.username,
    )
    session.add(store)
    await session.commit()
    await session.refresh(store)
    await audit.record(
        session,
        actor=user,
        action=audit.ACTION_STORE_CREATE,
        object_type="store",
        object_id=store.id,
        object_label=store.code,
        ip=client_ip(request),
    )
    return {"store": {"id": store.id, "code": store.code, "name": store.name}}


@router.patch("/{store_id}", dependencies=[Depends(csrf_guard)])
async def update_store(
    store_id: int,
    payload: dict,
    request: Request,
    user: User = Depends(require_user),
    session: AsyncSession = Depends(get_session),
    cipher: PasswordCipher = Depends(get_cipher),
) -> dict:
    store = await session.get(Store, store_id)
    if store is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Магазин не найден")

    # Границу прав держит выбор модели по роли, а не список полей от клиента.
    if user.role == ROLE_LINE1:
        data = StoreUpdateLine1(**payload).model_dump(exclude_unset=True)
    elif user.role in CAN_EDIT_STORES:
        data = StoreUpdateFull(**payload).model_dump(exclude_unset=True)
    else:
        raise HTTPException(status.HTTP_403_FORBIDDEN)

    password = data.pop("password", None)
    before = {k: getattr(store, k, None) for k in data}
    for field, value in data.items():
        setattr(store, field, value)
    if password:  # пустой пароль означает «не менять» — как в legacy-форме
        store.password_encrypted = cipher.encrypt(password)
    store.updated_by = user.username
    await session.commit()

    changed = audit.diff_fields(before, data)
    if password:
        changed["password"] = ["***", "***"]  # факт смены пишем, значения — никогда
    await audit.record(
        session,
        actor=user,
        action=audit.ACTION_STORE_UPDATE,
        object_type="store",
        object_id=store.id,
        object_label=store.code,
        details=changed or None,
        ip=client_ip(request),
    )
    return {"ok": True, "changed": list(changed)}


@router.delete("/{store_id}", dependencies=[Depends(csrf_guard)])
async def delete_store(
    store_id: int,
    request: Request,
    user: User = Depends(require_role(*CAN_EDIT_STORES)),
    session: AsyncSession = Depends(get_session),
) -> dict:
    store = await session.get(Store, store_id)
    if store is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Магазин не найден")
    code = store.code
    await session.delete(store)
    await session.commit()
    await audit.record(
        session,
        actor=user,
        action=audit.ACTION_STORE_DELETE,
        object_type="store",
        object_id=store_id,
        object_label=code,
        ip=client_ip(request),
    )
    return {"ok": True}


@router.post("/{store_id}/reveal-password", dependencies=[Depends(csrf_guard)])
async def reveal_password(
    store_id: int,
    request: Request,
    user: User = Depends(require_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_config),
    cipher: PasswordCipher = Depends(get_cipher),
) -> dict:
    """Показать пароль роутера магазина.

    POST, а не GET: в legacy-сайте это был GET вообще без проверки роли — любой
    залогиненный мог перебором выкачать все креды, а GET к тому же срабатывает от
    <img> и оседает в логах прокси. Каждое раскрытие пишется в аудит.
    """
    store = await session.get(Store, store_id)
    if store is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Магазин не найден")

    if user.role == ROLE_LINE1:
        await audit.record(
            session,
            actor=user,
            action=audit.ACTION_PASSWORD_REVEAL,
            object_type="store",
            object_id=store.id,
            object_label=store.code,
            details={"shared": True},
            ip=client_ip(request),
        )
        return {"login": settings.line1_login, "password": settings.line1_password}

    try:
        password = cipher.decrypt(store.password_encrypted)
    except CryptoError as exc:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, str(exc)) from exc
    await audit.record(
        session,
        actor=user,
        action=audit.ACTION_PASSWORD_REVEAL,
        object_type="store",
        object_id=store.id,
        object_label=store.code,
        details={"shared": False},
        ip=client_ip(request),
    )
    return {"login": store.login_mikrotik, "password": password}
