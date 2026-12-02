"""Admin login (JWT) + Excel upload endpoints + admin HTML page at /api/admin."""
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated

import jwt
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import HTMLResponse
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jwt.exceptions import InvalidTokenError
from pwdlib import PasswordHash
from pydantic import BaseModel

import content
from database import db

ADMIN_USERNAME = os.environ["ADMIN_USERNAME"]
ADMIN_PASSWORD = os.environ["ADMIN_PASSWORD"]
JWT_SECRET = os.environ["JWT_SECRET"]
JWT_ALGORITHM = "HS256"
JWT_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", "30"))
MAX_FAILED_LOGINS = 5
LOCK_MINUTES = 15
MAX_UPLOAD_BYTES = 10 * 1024 * 1024

password_hash = PasswordHash.recommended()
# Equal-cost verification prevents username-enumeration timing differences.
dummy_hash = password_hash.hash("dummy-password-used-only-for-timing")
oauth2 = OAuth2PasswordBearer(tokenUrl="/api/admin/token")

router = APIRouter(prefix="/api/admin")
ADMIN_HTML = (Path(__file__).parent / "admin.html").read_text(encoding="utf-8")


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class LockUpdate(BaseModel):
    is_locked: bool


async def seed_admin():
    """Single admin account from env. Re-hashes when the env password changes."""
    admin = await db.admins.find_one({"username": ADMIN_USERNAME})
    if admin and password_hash.verify(ADMIN_PASSWORD, admin["password_hash"]):
        return
    await db.admins.update_one(
        {"username": ADMIN_USERNAME},
        {"$set": {"password_hash": password_hash.hash(ADMIN_PASSWORD)},
         "$setOnInsert": {"created_at": datetime.now(timezone.utc)}},
        upsert=True,
    )


def make_token(username: str) -> str:
    now = datetime.now(timezone.utc)
    claims = {"sub": username, "role": "admin", "iat": now, "exp": now + timedelta(minutes=JWT_MINUTES)}
    return jwt.encode(claims, JWT_SECRET, algorithm=JWT_ALGORITHM)


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    return forwarded.split(",")[0].strip() if forwarded else request.client.host


@router.post("/token", response_model=Token)
async def login(request: Request, form: Annotated[OAuth2PasswordRequestForm, Depends()]):
    ip = _client_ip(request)
    attempt = await db.login_attempts.find_one({"ip": ip})
    if attempt and attempt.get("locked_until") and attempt["locked_until"] > datetime.utcnow():
        raise HTTPException(status_code=429, detail="Çok fazla hatalı deneme. 15 dakika sonra tekrar deneyin.")

    admin = await db.admins.find_one({"username": form.username})
    stored = admin["password_hash"] if admin else dummy_hash
    valid = password_hash.verify(form.password, stored)
    if not admin or not valid:
        failed = (attempt or {}).get("count", 0) + 1
        update = {"count": failed}
        if failed >= MAX_FAILED_LOGINS:
            update = {"count": 0, "locked_until": datetime.utcnow() + timedelta(minutes=LOCK_MINUTES)}
        await db.login_attempts.update_one({"ip": ip}, {"$set": update}, upsert=True)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Kullanıcı adı veya şifre hatalı",
            headers={"WWW-Authenticate": "Bearer"},
        )
    await db.login_attempts.update_one({"ip": ip}, {"$set": {"count": 0, "locked_until": None}})
    return Token(access_token=make_token(admin["username"]))


async def require_admin(token: Annotated[str, Depends(oauth2)]):
    error = HTTPException(
        status_code=401, detail="Oturum geçersiz veya süresi doldu",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        claims = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        if claims.get("role") != "admin" or claims.get("sub") != ADMIN_USERNAME:
            raise error
    except (InvalidTokenError, KeyError, TypeError):
        raise error
    admin = await db.admins.find_one({"username": claims["sub"]})
    if not admin:
        raise error
    return admin


@router.get("", response_class=HTMLResponse)
async def admin_page():
    # The shell contains no secrets. Actual admin operations are protected.
    return HTMLResponse(ADMIN_HTML)


@router.get("/episodes")
async def list_episodes(_: Annotated[dict, Depends(require_admin)]):
    return await content.get_episodes()


async def _parse_upload(file: UploadFile) -> dict:
    if not file.filename or not file.filename.lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(400, "Lütfen .xlsx uzantılı bir Excel dosyası yükleyin")
    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Dosya 10 MB'den büyük")
    try:
        return content.parse_workbook(data)
    except ValueError as e:
        raise HTTPException(400, str(e))


def _comparable(questions):
    return sorted(
        (q["id"], q["text"], tuple(sorted(q["options"].items())), q["correct_answer"], q["difficulty"], q["points"])
        for q in questions
    )


@router.post("/preview")
async def preview_excel(file: UploadFile = File(...), _: dict = Depends(require_admin)):
    """Parse the Excel and compare every episode with what is live. Nothing is saved."""
    parsed = await _parse_upload(file)
    live = {e["id"]: e for e in await content.get_episodes()}
    result = []
    for ep in parsed["episodes"]:
        current = live.get(ep["id"])
        if current is None:
            state = "new"
        else:
            same_meta = all(current.get(k) == ep[k] for k in ("name", "is_locked", "description"))
            same_questions = _comparable(await content.get_questions([ep["id"]])) == _comparable(ep["questions"])
            state = "same" if same_meta and same_questions else "changed"
        result.append({
            "id": ep["id"],
            "name": ep["name"],
            "is_locked": ep["is_locked"],
            "question_count": len(ep["questions"]),
            "state": state,
            "errors": ep["errors"],
        })
    return {"episodes": result, "errors": parsed["errors"]}


@router.post("/publish")
async def publish_excel(
    file: UploadFile = File(...),
    episode_ids: str = Form(...),
    _: dict = Depends(require_admin),
):
    """Replace the selected episodes (metadata + questions) with the Excel content."""
    try:
        wanted = {int(x) for x in episode_ids.split(",") if x.strip()}
    except ValueError:
        raise HTTPException(400, "Geçersiz bölüm seçimi")
    if not wanted:
        raise HTTPException(400, "En az bir bölüm seçin")

    parsed = await _parse_upload(file)
    by_id = {ep["id"]: ep for ep in parsed["episodes"]}
    missing = wanted - by_id.keys()
    if missing:
        raise HTTPException(400, f"Excel'de bulunmayan bölüm: {sorted(missing)}")
    broken = [i for i in sorted(wanted) if by_id[i]["errors"]]
    if broken:
        raise HTTPException(400, f"Hatalı satır içeren bölümler yayınlanamaz: {broken}")

    for i in sorted(wanted):
        await content.replace_episode(by_id[i])
    return {"ok": True, "published": sorted(wanted)}


@router.post("/episodes/{episode_id}/lock")
async def set_episode_lock(episode_id: int, body: LockUpdate, _: Annotated[dict, Depends(require_admin)]):
    episode = await db.episodes.find_one({"id": episode_id})
    if not episode:
        raise HTTPException(404, "Bölüm bulunamadı")
    if not body.is_locked and not await content.get_questions([episode_id]):
        raise HTTPException(400, "Sorusu olmayan bölüm açılamaz")
    await db.episodes.update_one({"id": episode_id}, {"$set": {"is_locked": body.is_locked}})
    return {"ok": True, "id": episode_id, "is_locked": body.is_locked}
