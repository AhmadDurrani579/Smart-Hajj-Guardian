
from datetime import datetime

from pydantic import BaseModel, Field
from pydantic import BaseModel, Field, field_validator


class AdminUserListItem(BaseModel):
    id: int
    name: str
    email: str
    is_active: bool
    registered_at: datetime


class AdminUserListResponse(BaseModel):
    items: list[AdminUserListItem]
    total: int
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)

class AdminUserStatusRequest(BaseModel):
    is_active: bool
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Reason is required")
        return value


class AdminUserStatusResponse(BaseModel):
    id: int
    is_active: bool