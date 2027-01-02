# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal, Self

import isodate
from pydantic import (
    MISSING,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    model_validator,
)


def _parse_time(value: object) -> datetime:
    try:
        parsed = isodate.parse_datetime(value)
        if parsed.tzinfo is None:
            raise ValueError("missing timezone")
        return parsed.astimezone(isodate.UTC).replace(tzinfo=None, microsecond=0)
    except (AttributeError, TypeError, ValueError, OverflowError, isodate.ISO8601Error):
        raise ValueError(
            "must be an RFC 3339 time with a timezone, for example 2026-01-31T12:00:00Z"
        )


RequestTime = Annotated[datetime, BeforeValidator(_parse_time)]
MembershipType = Literal["normal", "ldap", "inverted"]


class RequestModel(BaseModel):
    """Base class for request bodies."""

    model_config = ConfigDict(strict=True, extra="forbid")


class FormModel(BaseModel):
    """Base class for form bodies, where a value is a string and an empty one is not set."""

    model_config = ConfigDict(extra="ignore")

    @model_validator(mode="before")
    @classmethod
    def _remove_empty_values(cls, values: dict[str, object]) -> dict[str, object]:
        return {name: value for name, value in values.items() if value != ""}


class ResponseModel(BaseModel):
    """Base class for response bodies."""

    model_config = ConfigDict(strict=True, extra="forbid")


class FieldErrorResponse(ResponseModel):
    field: str
    message: str


class ProblemResponse(ResponseModel):
    """An error as application/problem+json (RFC 9457)."""

    title: str
    status: int
    detail: str | MISSING = MISSING
    errors: list[FieldErrorResponse] | MISSING = MISSING


class UserResponse(ResponseModel):
    """A user inside another object, or in a list."""

    user_name: str
    display_name: str | None
    email_address: str | None
    disabled: bool
    removed: AwareDatetime | None


class GroupSummaryResponse(ResponseModel):
    """A group inside another object."""

    id: int
    group_name: str
    display_name: str | None
    description: str | None
    membership_type: MembershipType
    ldap: bool


class ListQuery[SortField: str](BaseModel):
    """The query parameters of a list which can be sorted by SortField."""

    model_config = ConfigDict(extra="forbid")

    q: str = ""
    page: int = Field(default=1, ge=1)
    page_size: int | MISSING = Field(default=MISSING, ge=1)
    sort_by: SortField | MISSING = MISSING
    order: Literal["asc", "desc"] = "asc"

    def with_default_page_size(self, page_size: int) -> Self:
        """Return the query with this page size if the request has none."""
        if self.page_size is not MISSING:
            return self
        return self.model_copy(update={"page_size": page_size})


@dataclass(frozen=True)
class Page[Entry]:
    entries: list[Entry]
    count: int
    page: int
    page_size: int


class ListResponse[Entry: ResponseModel](ResponseModel):
    """One page of a list."""

    entries: list[Entry]
    count: int
    page: int
    page_size: int
    q: str | MISSING = MISSING
    sort_by: str | MISSING = MISSING
    order: Literal["asc", "desc"] | MISSING = MISSING

    @classmethod
    def from_page(cls, entries: Sequence[Entry], page: Page, query: ListQuery) -> Self:
        """Return the response for a page whose entries are already converted."""
        is_sorted = query.sort_by is not MISSING
        return cls(
            entries=list(entries),
            count=page.count,
            page=page.page,
            page_size=page.page_size,
            q=query.q or MISSING,
            sort_by=query.sort_by,
            order=query.order if is_sorted else MISSING,
        )
