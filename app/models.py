import re
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from .urls import MAX_URL_LENGTH, canonical_url

TAG_PATTERN = re.compile(r"^[a-z0-9][a-z0-9 -]{0,39}$")


def normalize_tag(value: str) -> str:
    tag = " ".join(value.split()).lower()
    if not TAG_PATTERN.match(tag):
        raise ValueError("tags use a-z, 0-9, spaces and hyphens (40 characters max)")
    return tag


def _checked_url(value: str) -> str:
    canonical_url(value)
    return value.strip()


Text = Annotated[str, StringConstraints(strip_whitespace=True)]
Tag = Annotated[str, AfterValidator(normalize_tag)]


class ItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: Annotated[str, Field(max_length=MAX_URL_LENGTH), AfterValidator(_checked_url)]
    title: Annotated[Text, Field(min_length=1, max_length=300)]
    summary: Annotated[Text, Field(max_length=5000)] = ""
    source: Annotated[Text, Field(max_length=100)] = ""
    published_at: datetime | None = None
    tags: Annotated[list[Tag], Field(max_length=10)] = []


class IngestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: Annotated[list[ItemIn], Field(min_length=1, max_length=100)]
