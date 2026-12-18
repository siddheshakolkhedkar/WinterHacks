from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints

NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2048)]
KeyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=512)]


class RequestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class VapidPublicKeyResponse(BaseModel):
    configured: bool
    public_key: str | None = None


class PushSubscriptionKeys(RequestBody):
    p256dh: KeyStr
    auth: KeyStr


class PushSubscribeRequest(RequestBody):
    endpoint: NonEmptyStr
    keys: PushSubscriptionKeys


class PushUnsubscribeRequest(RequestBody):
    endpoint: NonEmptyStr


class PushSubscriptionResponse(BaseModel):
    id: UUID
    endpoint: str
    is_active: bool
    created_at: datetime


class PushUnsubscribeResponse(BaseModel):
    deactivated: bool
    idempotent: bool = False
