


from pydantic import Field
from pydantic import field_validator
from typing import Literal

from Asterisk_Project.routers.utils import InputModel


class ExtensionCreate(InputModel):
    context: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    exten: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_*#.-]+$")
    priority: int = Field(default=1, ge=1)
    app: Literal["Dial", "NoOp", "Playback", "Hangup"]
    appdata: str = Field(default="", max_length=256)

    @field_validator("appdata")
    @classmethod
    def validate_appdata(cls, value: str) -> str:
        if "\r" in value or "\n" in value:
            raise ValueError("appdata cannot contain newlines")
        return value
