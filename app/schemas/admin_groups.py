
from datetime import datetime

from pydantic import BaseModel, Field, field_validator


class AdminGroupLeader(BaseModel):
    id: int
    name: str


class AdminGroupMember(BaseModel):
    id: int
    name: str
    role: str


class AdminGroupListItem(BaseModel):
    id: int
    name: str
    leader: AdminGroupLeader
    member_count: int
    is_active: bool
    created_at: datetime


class AdminGroupListResponse(BaseModel):
    items: list[AdminGroupListItem]
    total: int
    page: int
    page_size: int


class AdminGroupDetail(AdminGroupListItem):
    members: list[AdminGroupMember]


class AdminGroupStatusRequest(BaseModel):
    is_active: bool
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("Reason is required")

        return value


class AdminGroupStatusResponse(BaseModel):
    id: int
    is_active: bool
