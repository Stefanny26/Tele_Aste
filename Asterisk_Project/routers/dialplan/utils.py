from typing import Literal

from pydantic import Field, field_validator, model_validator

from ..utils import InputModel


class DialplanPush(InputModel):
    extension: str = Field(min_length=1, max_length=100)


class DialplanRuleCreate(InputModel):
    context: str = Field(
        min_length=1,
        max_length=40,
        pattern=r"^[A-Za-z0-9_-]+$",
    )
    exten: str = Field(
        min_length=1,
        max_length=40,
        pattern=r"^[A-Za-z0-9_*#.-]+$",
    )
    priority: int = Field(default=1, ge=1)
    app: Literal["Dial", "NoOp", "Playback", "Hangup"]
    appdata: str = Field(default="", max_length=256)

    @field_validator("appdata")
    @classmethod
    def validate_appdata(cls, value: str) -> str:
        if "\r" in value or "\n" in value:
            raise ValueError("appdata cannot contain newlines")
        return value


class DialplanRuleUpdate(InputModel):
    context: str | None = Field(
        default=None,
        min_length=1,
        max_length=40,
        pattern=r"^[A-Za-z0-9_-]+$",
    )
    exten: str | None = Field(
        default=None,
        min_length=1,
        max_length=40,
        pattern=r"^[A-Za-z0-9_*#.-]+$",
    )
    priority: int | None = Field(default=None, ge=1)
    app: Literal["Dial", "NoOp", "Playback", "Hangup"] | None = None
    appdata: str | None = Field(default=None, max_length=256)

    @field_validator("appdata")
    @classmethod
    def validate_appdata(cls, value: str | None) -> str | None:
        if value is not None and ("\r" in value or "\n" in value):
            raise ValueError("appdata cannot contain newlines")
        return value

    @model_validator(mode="after")
    def validate_update(self):
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")

        for field in ("context", "exten", "priority", "app"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")

        return self
