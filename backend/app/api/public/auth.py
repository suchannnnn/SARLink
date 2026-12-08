"""POST /api/v1/auth/login - sign in and receive a token (rate limited, audited)."""
from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...config import get_settings
from ...db import get_db
from ...errors import ApiError
from ...models import User
from ...ratelimit import limit
from ...schemas import LoginIn, TokenOut
from ...security import ANY_USER, CurrentUser, client_ip, create_token, verify_password
from ...services import audit

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def login_user(body: LoginIn, request: Request, db: Session, channel: str) -> TokenOut:
    user = db.scalar(select(User).where(User.username == body.username))
    if not user or not verify_password(body.password, user.password_hash):
        audit.write(body.username, f"login:{channel}", "failed", client_ip(request), "bad username or password")
        raise ApiError(401, "wrong username or password")
    audit.write(user.username, f"login:{channel}", "success", client_ip(request), f"role {user.role}")
    return TokenOut(accessToken=create_token(user), role=user.role, username=user.username,
                    expiresInMinutes=get_settings().jwt_ttl_minutes)


@router.post("/login", response_model=TokenOut,
             dependencies=[Depends(limit("login", get_settings().rate_login_per_min))])
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    return login_user(body, request, db, "public")


@router.get("/me")
def me(user: CurrentUser = Depends(ANY_USER)):
    return {"username": user.username, "role": user.role}
