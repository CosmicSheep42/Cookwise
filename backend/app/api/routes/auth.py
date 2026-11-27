import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.time import utc_now_naive
from app.db.session import get_db
from app.models.user import User
from app.models.user_session import UserSession
from app.schemas.user import AccountCredentials, AccountTokenResponse, UserAllergyPayload, UserResponse, UserUsernamePayload
from app.services.authentication import create_session, hash_password, hash_session_token, verify_password


router = APIRouter(prefix="/auth", tags=["auth"])
USERNAME_CHANGE_COOLDOWN_DAYS = 30
_bearer = HTTPBearer(auto_error=False)


@router.post("/register", response_model=AccountTokenResponse, status_code=status.HTTP_201_CREATED)
def register(
    payload: AccountCredentials,
    db: Session = Depends(get_db),
) -> AccountTokenResponse:
    existing_user = db.query(User).filter(func.lower(User.username) == payload.username.lower()).first()
    if existing_user:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Username already in use")

    user = User(
        auth_user_id=f"local_{uuid.uuid4().hex}",
        username=payload.username,
        password_hash=hash_password(payload.password),
        have_username=True,
    )
    db.add(user)
    try:
        db.flush()
        token = create_session(db, user)
        db.commit()
        db.refresh(user)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Username already in use") from None
    return AccountTokenResponse(access_token=token, user=user)


@router.post("/login", response_model=AccountTokenResponse)
def login(payload: AccountCredentials, db: Session = Depends(get_db)) -> AccountTokenResponse:
    user = db.query(User).filter(func.lower(User.username) == payload.username.lower()).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password")

    token = create_session(db, user)
    db.commit()
    return AccountTokenResponse(access_token=token, user=user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    current_user: User = Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> Response:
    if credentials is not None:
        db.query(UserSession).filter(
            UserSession.user_id == current_user.id,
            UserSession.token_hash == hash_session_token(credentials.credentials),
        ).delete(synchronize_session=False)
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)) -> User:
    return current_user


@router.put("/me/allergies", response_model=UserResponse)
def update_my_allergies(
    payload: UserAllergyPayload,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    for field, value in payload.model_dump().items():
        setattr(current_user, field, value)

    db.add(current_user)
    db.commit()
    db.refresh(current_user)
    return current_user


@router.put("/me/username", response_model=UserResponse)
def update_my_username(
    payload: UserUsernamePayload,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    now = utc_now_naive()

    if (
        current_user.have_username
        and current_user.username
        and current_user.username_updated_at is not None
    ):
        next_available_at = current_user.username_updated_at + timedelta(days=USERNAME_CHANGE_COOLDOWN_DAYS)
        if now < next_available_at:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Username can only be changed every 30 days. Try again after {next_available_at.isoformat()} UTC.",
            )

    existing_user = (
        db.query(User)
        .filter(func.lower(User.username) == payload.username.lower(), User.id != current_user.id)
        .first()
    )
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username already in use",
        )

    current_user.username = payload.username
    current_user.have_username = True
    current_user.username_updated_at = now
    db.add(current_user)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username already in use",
        ) from None

    db.refresh(current_user)
    return current_user
