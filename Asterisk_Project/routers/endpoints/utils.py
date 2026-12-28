from ..utils import InputModel
from pydantic import Field,model_validator
from typing import Literal

class EndpointCreate(InputModel):
    id_conjunto: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_.-]+$")
    id_equipo: str | None = Field(default=None, min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.-]+$")
    id_residente: str = Field(min_length=1, max_length=40)
    separator: str = Field(default="K", min_length=1, max_length=1, pattern=r"^K$")
    transport: Literal["udp", "ws"]
    context: str = Field(
        default="internal",
        min_length=1,
        max_length=40,
        pattern=r"^[A-Za-z0-9_-]+$",
    )
    max_contacts: int = Field(default=1, ge=1, le=20)

class TrunkCreate(InputModel):
    name: str = Field(min_length=1, max_length=100)
    context: str = Field(
        default="internal",
        min_length=1,
        max_length=40,
        pattern=r"^[A-Za-z0-9_-]+$",
    )
    max_contacts: int = Field(default=1, ge=1, le=20)

    @model_validator(mode="after")
    def validate_name(self):
        self.name = " ".join(self.name.split())
        if not self.name or any(
            character not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-"
            for character in self.name
        ):
            raise ValueError(
                "name must be a valid PJSIP endpoint identifier"
            )
    
        return self


class EndpointStatusUpdate(InputModel):
    estado: bool


class EndpointUpdate(InputModel):
    id_residente: str | None = Field(default=None, min_length=1, max_length=40)
    id_equipo: str | None = Field(
        default=None, min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.-]+$"
    )
    transport: Literal["udp", "ws"] | None = None
    context: str | None = Field(
        default=None,
        min_length=1,
        max_length=40,
        pattern=r"^[A-Za-z0-9_-]+$",
    )
    max_contacts: int | None = Field(default=None, ge=1, le=20)

    @model_validator(mode="after")
    def validate_update(self):
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")

        non_nullable_fields = {
            "transport",
            "context",
            "max_contacts",
        }
        for field in non_nullable_fields.intersection(self.model_fields_set):
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")

        return self


class ResidentCreate(InputModel):
    id_conjunto: str = Field(
        min_length=1,
        max_length=40,
        pattern=r"^[A-Za-z0-9_.-]+$",
    )
    id_residente: str = Field(min_length=1, max_length=40)
    nombres: str = Field(min_length=1, max_length=100)
    apellidos: str = Field(min_length=1, max_length=100)
    id_unidad_habitacional: str | None = Field(default=None, max_length=40)

    @model_validator(mode="after")
    def normalize_names(self):
        self.nombres = " ".join(self.nombres.split())
        self.apellidos = " ".join(self.apellidos.split())
        if any(
            character in f"{self.nombres} {self.apellidos}"
            for character in "<>\r\n"
        ):
            raise ValueError(
                "nombres and apellidos cannot contain angle brackets or newlines"
            )
        return self


class ResidentUpdate(InputModel):
    nombres: str | None = Field(default=None, min_length=1, max_length=100)
    apellidos: str | None = Field(default=None, min_length=1, max_length=100)
    id_unidad_habitacional: str | None = Field(default=None, max_length=40)

    @model_validator(mode="after")
    def validate_update(self):
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        for field in ("nombres", "apellidos"):
            if field in self.model_fields_set:
                value = getattr(self, field)
                if value is None:
                    raise ValueError(f"{field} cannot be null")
                normalized = " ".join(value.split())
                if not normalized:
                    raise ValueError(f"{field} cannot be empty")
                if any(character in normalized for character in "<>\r\n"):
                    raise ValueError(
                        "nombres and apellidos cannot contain angle brackets or newlines"
                    )
                setattr(self, field, normalized)
        return self


class InternalEndpointCreate(InputModel):
    extension: str = Field(min_length=4, max_length=4, pattern=r"^[0-9]{4}$")
    id_equipo: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.-]+$")
    transport: Literal["udp", "ws"]
    context: str = Field(
        default="internal",
        min_length=1,
        max_length=40,
        pattern=r"^[A-Za-z0-9_-]+$",
    )
    max_contacts: int = Field(default=1, ge=1, le=20)


class EndpointBatchCreate(InputModel):
    id_conjunto: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_.-]+$")
    id_personas: list["EndpointBatchPerson"] = Field(min_length=1, max_length=500)
    transport: Literal["udp", "ws"]
    separator: str = Field(default="K", min_length=1, max_length=1, pattern=r"^K$")
    context: str = Field(
        default="internal",
        min_length=1,
        max_length=40,
        pattern=r"^[A-Za-z0-9_-]+$",
    )
    max_contacts: int = Field(default=1, ge=1, le=20)
    
    @model_validator(mode="after")
    def validate_unique_residents(self):
        resident_ids = [person.id_residente for person in self.id_personas]

        if len(resident_ids) != len(set(resident_ids)):
            raise ValueError(
                "id_personas cannot contain duplicate id_residente values"
            )

        return self


class EndpointBatchPerson(InputModel):
    id_residente: str = Field(min_length=1, max_length=40)
    id_equipo: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.-]+$")
    name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def validate_person(self):
        self.name = " ".join(self.name.split())
        self.last_name = " ".join(self.last_name.split())
        if any(character in f"{self.name} {self.last_name}" for character in "<>\r\n"):
            raise ValueError("name and last_name cannot contain angle brackets or newlines")
        return self

    @property
    def caller_name(self) -> str:
        return f"{self.name} {self.last_name}"


class EndpointBatchDelete(InputModel):
    id_clientes: list[str] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def validate_endpoint_ids(self):
        if any(not id_cliente or len(id_cliente) > 100 for id_cliente in self.id_clientes):
            raise ValueError("id_clientes values must contain 1 to 100 characters")
        if len(set(self.id_clientes)) != len(self.id_clientes):
            raise ValueError("id_clientes cannot contain duplicates")
        return self


class EquipmentCreate(InputModel):
    id_equipo: str = Field(
        min_length=1,
        max_length=100,
        pattern=r"^[A-Za-z0-9_.-]+$",
    )
    id_conjunto: str = Field(
        min_length=1,
        max_length=40,
        pattern=r"^[A-Za-z0-9_.-]+$",
    )
    nombre: str = Field(min_length=1, max_length=100)
    detalle: str | None = Field(default=None, max_length=500)


class EquipmentUpdate(InputModel):
    nombre: str | None = Field(default=None, min_length=1, max_length=100)
    detalle: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_update(self):
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        if "nombre" in self.model_fields_set and self.nombre is None:
            raise ValueError("nombre cannot be null")
        return self


class CallOriginate(InputModel):
    origen: str = Field(
        min_length=1,
        max_length=40,
        pattern=r"^[A-Za-z0-9_.-]+$",
    )
    destino: str = Field(
        min_length=1,
        max_length=40,
        pattern=r"^[A-Za-z0-9_.-]+$",
    )
    timeout: int = Field(default=30, ge=5, le=60)

    @model_validator(mode="after")
    def validate_extensions(self):
        if self.origen == self.destino:
            raise ValueError("origen y destino deben ser diferentes")
        return self


class CallHangup(InputModel):
    channel: str = Field(
        min_length=1,
        max_length=200,
        pattern=r"^PJSIP/[A-Za-z0-9_.-]+-[A-Za-z0-9a-fA-F]+$",
    )