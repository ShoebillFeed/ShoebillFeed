import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.models.api_token import ApiToken
from app.models.user import User
from app.services.auth import get_current_user, generate_api_token
from app.services.token_scopes import ALL_SCOPES, normalize_scopes

router = APIRouter()

# A token created minutes ago has obviously not been used yet; flagging it
# would make the badge meaningless. Same "too new to judge" grace the
# stale-source badge uses (api/sources.py::_is_stale), just a longer window:
# an API token is often minted days before the integration that will use it.
_UNUSED_GRACE_DAYS = 30

# A token that worked once and then went quiet. Longer than the unused
# window on purpose -- an integration that runs monthly is not abandoned,
# and a false "revoke me" prompt is worse than no prompt.
_DORMANT_AFTER_DAYS = 90


def _is_unused(token: ApiToken, now: datetime) -> bool:
    """Never used at all, and old enough that we would expect it to have
    been. The clearest revocation candidate: whatever it was minted for
    either never got built or never worked."""
    if token.last_used_at is not None:
        return False
    return (now - token.created_at) >= timedelta(days=_UNUSED_GRACE_DAYS)


def _is_dormant(token: ApiToken, now: datetime) -> bool:
    """Used at some point, but not recently. Distinct from unused: this one
    demonstrably worked, so it is a live credential for something that may
    no longer exist."""
    if token.last_used_at is None:
        return False
    return (now - token.last_used_at) >= timedelta(days=_DORMANT_AFTER_DAYS)


class TokenCreate(BaseModel):
    name: str
    # None means unrestricted, matching the column default and every token
    # that predates scopes. An explicit [] is a valid, if useless, choice.
    scopes: Optional[list[str]] = None


class TokenResponse(BaseModel):
    id: uuid.UUID
    name: str
    created_at: datetime
    last_used_at: Optional[datetime]
    scopes: Optional[list[str]] = None
    # Server-computed revocation hints, same convention as
    # SourceOut.is_stale: the thresholds belong next to the data, not
    # duplicated in the UI. Mutually exclusive by construction -- a token
    # either has a last_used_at or it doesn't.
    is_unused: bool = False
    is_dormant: bool = False


class ScopeInfo(BaseModel):
    key: str
    description: str


class TokenCreateResponse(TokenResponse):
    token: str


@router.get("", response_model=list[TokenResponse])
def list_tokens(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    tokens = db.scalars(
        select(ApiToken)
        .where(ApiToken.user_id == current_user.id)
        .order_by(ApiToken.created_at.desc())
    ).all()
    now = datetime.now(timezone.utc)
    return [
        TokenResponse(
            id=t.id,
            name=t.name,
            created_at=t.created_at,
            last_used_at=t.last_used_at,
            scopes=t.scopes,
            is_unused=_is_unused(t, now),
            is_dormant=_is_dormant(t, now),
        )
        for t in tokens
    ]


@router.get("/scopes", response_model=list[ScopeInfo])
def list_scopes():
    """The capability scopes a token can be limited to, for the settings UI.

    Declared before /{token_id} would ever be a concern -- it isn't here,
    since that route is DELETE-only -- and deliberately not gated on token
    auth, which cannot reach /api/tokens at all (see token_scopes.py).
    """
    return [ScopeInfo(key=key, description=desc) for key, desc in ALL_SCOPES.items()]


@router.post("", response_model=TokenCreateResponse, status_code=201)
def create_token(
    payload: TokenCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Token name is required")

    plaintext, token_hash = generate_api_token()
    token = ApiToken(
        user_id=current_user.id,
        name=name,
        # Unknown scope names are dropped rather than rejected: a client
        # built against a newer scope list shouldn't fail outright, it should
        # get the subset this server actually understands.
        scopes=normalize_scopes(payload.scopes),
        token_hash=token_hash,
    )
    db.add(token)
    db.commit()
    db.refresh(token)

    return TokenCreateResponse(
        id=token.id,
        name=token.name,
        created_at=token.created_at,
        last_used_at=token.last_used_at,
        scopes=token.scopes,
        token=plaintext,
    )


@router.delete("/{token_id}", status_code=204)
def delete_token(
    token_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    token = db.scalar(
        select(ApiToken).where(
            ApiToken.id == token_id,
            ApiToken.user_id == current_user.id,
        )
    )
    if not token:
        raise HTTPException(status_code=404, detail="Token not found")
    db.delete(token)
    db.commit()
