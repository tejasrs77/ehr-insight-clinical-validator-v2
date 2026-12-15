import hashlib
from collections import deque
from datetime import timedelta
from secrets import token_urlsafe
from threading import Lock
from time import monotonic

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import HTTPException
from sqlalchemy import select, update

from .db import Audit, Grant, LoginSession, Patient, RefreshToken, User, utcnow

ACCESS_MINUTES = 10
SESSION_HOURS = 8
COOKIE = "ehr_refresh"
ISSUER = "ehr-platform"
hasher = PasswordHasher()
dummy_hash = hasher.hash(token_urlsafe(24))


class RateLimit:
    def __init__(self, count, window=60, capacity=8192):
        self.count = count
        self.window = window
        self.capacity = capacity
        self.lock = Lock()
        self.attempts = {}

    def check(self, key):
        now = monotonic()
        with self.lock:
            expired = [
                item
                for item, events in self.attempts.items()
                if events[-1] <= now - self.window
            ]
            for item in expired:
                del self.attempts[item]
            if key not in self.attempts and len(self.attempts) >= self.capacity:
                raise HTTPException(429, "Rate limit exceeded.")
            events = self.attempts.setdefault(key, deque())
            while events and events[0] <= now - self.window:
                events.popleft()
            if len(events) >= self.count:
                raise HTTPException(429, "Rate limit exceeded.")
            events.append(now)


def audit(db, request, actor, action, target=None):
    db.add(
        Audit(
            actor=actor,
            action=action,
            target=target,
            request_id=request.state.request_id,
        )
    )


def invalid_credentials():
    return HTTPException(
        401, "Authentication required.", headers={"WWW-Authenticate": "Bearer"}
    )


def authenticate(db, username, password):
    user = db.scalar(select(User).where(User.username == username.lower()))
    try:
        hasher.verify(user.password_hash if user else dummy_hash, password)
    except (VerificationError, InvalidHashError):
        raise invalid_credentials() from None
    if not user or not user.active:
        raise invalid_credentials()
    if hasher.check_needs_rehash(user.password_hash):
        user.password_hash = hasher.hash(password)
    return user


def digest(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


def issue(db, settings, user, session=None):
    now = utcnow()
    if session is None:
        session = LoginSession(
            user_id=user.id, expires=now + timedelta(hours=SESSION_HOURS)
        )
        db.add(session)
        db.flush()
    raw = token_urlsafe(48)
    db.add(RefreshToken(digest=digest(raw), session_id=session.id))
    payload = {
        "sub": user.id,
        "sid": session.id,
        "iss": ISSUER,
        "iat": now,
        "exp": min(session.expires, now + timedelta(minutes=ACCESS_MINUTES)),
    }
    token = jwt.encode(
        payload, settings.jwt_secret.get_secret_value(), algorithm="HS256"
    )
    return token, raw


def rotate(db, settings, raw):
    if not raw or len(raw) > 100:
        raise invalid_credentials()
    token = db.get(RefreshToken, digest(raw))
    if token is None:
        raise invalid_credentials()
    session = db.scalar(
        select(LoginSession)
        .where(LoginSession.id == token.session_id)
        .with_for_update()
    )
    if not session or session.revoked or session.expires <= utcnow():
        raise invalid_credentials()
    claimed = db.execute(
        update(RefreshToken)
        .where(RefreshToken.digest == token.digest, RefreshToken.used.is_(False))
        .values(used=True)
    )
    if not claimed.rowcount:
        session.revoked = True
        db.commit()
        raise invalid_credentials()
    user = db.get(User, session.user_id)
    if not user or not user.active:
        raise invalid_credentials()
    return user, issue(db, settings, user, session)


def principal(db, settings, authorization):
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or len(token) > 4096:
        raise invalid_credentials()
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=["HS256"],
            issuer=ISSUER,
            options={"require": ["exp", "iat", "sub", "sid"]},
        )
    except jwt.PyJWTError:
        raise invalid_credentials() from None
    session = db.get(LoginSession, claims["sid"])
    if (
        not session
        or session.user_id != claims["sub"]
        or session.revoked
        or session.expires <= utcnow()
    ):
        raise invalid_credentials()
    user = db.get(User, session.user_id)
    if not user or not user.active:
        raise invalid_credentials()
    return user, session


def require_role(user, *roles):
    if user.role not in roles:
        raise HTTPException(403, "Insufficient permissions.")


def patient_scope(user):
    return (
        select(Patient)
        .join(Grant, Grant.patient_id == Patient.id)
        .where(Grant.user_id == user.id)
    )


def require_patient(db, user, patient_id):
    require_role(user, "admin", "clinician")
    if not db.get(Grant, (user.id, patient_id)):
        raise HTTPException(404, "Patient not found.")
    return db.get(Patient, patient_id)


def set_refresh(response, settings, raw):
    response.set_cookie(
        COOKIE,
        raw,
        max_age=SESSION_HOURS * 3600,
        httponly=True,
        secure=settings.secure_cookie,
        samesite="strict",
        path="/api/v1/auth",
    )
