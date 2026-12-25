from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

NonEmptyText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)
]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class RequestModel(BaseModel):
    """Rejects unknown fields, so typos and attempts to set server fields fail loudly."""

    model_config = ConfigDict(extra="forbid")


class ResponseModel(BaseModel):
    """Can be built directly from a database model."""

    model_config = ConfigDict(from_attributes=True)
