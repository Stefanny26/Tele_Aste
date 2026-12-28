from ..utils import InputModel
from pydantic import Field


class ComplexCreate(InputModel):
    id_conjunto: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_.-]+$")
    nombre: str = Field(min_length=1, max_length=100)
