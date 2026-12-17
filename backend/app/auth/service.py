"""로그인·회원가입 순서 조립. DB는 공용 함수 관문으로만 접근한다."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import HTTPException
from psycopg import Error as DatabaseError

from app.auth.config import AuthConfigurationError, auth_settings, signing_key
from app.auth.dependencies import unavailable
from app.auth.security import PASSWORD_HASHER, create_access_token, verify_password
from app.auth_schemas import LoginIn, LoginOut, SignupIn
from app.db import functions
from app.user_schemas import UserIn


def login(data: LoginIn) -> LoginOut:
    try:
        signing_key()
        credential = functions.get_auth_credentials(data.email)
        valid = verify_password(data.password.get_secret_value(), credential.password_hash if credential else None)
        if not valid or credential is None or not credential.is_active:
            raise HTTPException(401, "이메일 또는 비밀번호를 확인해 주세요.")
        now = datetime.now(timezone.utc)
        expires_at = (now + timedelta(minutes=auth_settings.auth_access_token_minutes)).replace(microsecond=0)
        sid = uuid4()
        token = create_access_token(credential.user.id, sid, issued_at=now, expires_at=expires_at)
        if not functions.create_auth_session(
            credential.user.id, sid, password_hash=credential.password_hash, created_at=now, expires_at=expires_at,
        ):
            raise HTTPException(401, "이메일 또는 비밀번호를 확인해 주세요.")
        return LoginOut(access_token=token, expires_in=int((expires_at - now).total_seconds()),
                        expires_at=expires_at, user=credential.user)
    except (DatabaseError, AuthConfigurationError):
        raise unavailable() from None


def signup(data: SignupIn) -> LoginOut:
    """회원가입 후 바로 로그인한다 (응답은 로그인과 같다).

    이름·이메일·휴대폰 형식은 UserIn 규칙 그대로 (잘못되면 422), 이미 있는 이메일·휴대폰은 409,
    AUTH_SIGNUP_ENABLED=false면 403. 비밀번호는 Argon2id 해시만 저장한다.
    """
    if not auth_settings.auth_signup_enabled:
        raise HTTPException(403, "지금은 회원가입을 받지 않아요.")
    try:
        user = UserIn(name=data.name, email=data.email, phone_number=data.phone_number)
    except ValueError as error:
        # 검증 메시지에는 비밀번호가 들어 있지 않다 (UserIn에는 비밀번호 칸이 없다)
        raise HTTPException(422, _first_message(error)) from None
    password = data.password.get_secret_value()
    try:
        signing_key()
        created_at = datetime.now(timezone.utc)
        functions.create_user_with_credentials(user, password_hash=PASSWORD_HASHER.hash(password), created_at=created_at)
    except functions.SignupConflict as error:
        raise HTTPException(409, str(error)) from None
    except (DatabaseError, AuthConfigurationError):
        raise unavailable() from None
    return login(LoginIn(email=user.email, password=password))


def _first_message(error: ValueError) -> str:
    """pydantic 검증 오류에서 사람이 읽을 첫 메시지만 ('Value error, ' 앞말 제거)."""
    errors = getattr(error, "errors", None)
    if callable(errors):
        for item in errors():
            message = str(item.get("msg", "")).removeprefix("Value error, ")
            if message:
                return message
    return "가입 정보를 확인해 주세요."
