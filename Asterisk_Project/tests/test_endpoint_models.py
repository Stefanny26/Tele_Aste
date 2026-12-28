import unittest

from pydantic import ValidationError

from routers.endpoints.utils import (
    EndpointCreate,
    EndpointUpdate,
    InternalEndpointCreate,
    ResidentCreate,
    ResidentUpdate,
)


class EndpointModelTests(unittest.TestCase):
    def test_endpoint_create_uses_resident_reference_without_personal_fields(self):
        endpoint = EndpointCreate(
            id_conjunto="set-a",
            id_residente="resident-a",
            transport="udp",
        )

        self.assertEqual(endpoint.id_residente, "resident-a")
        self.assertIsNone(endpoint.id_equipo)
        self.assertFalse(hasattr(endpoint, "extension"))
        self.assertFalse(hasattr(endpoint, "name"))
        with self.assertRaises(ValidationError):
            EndpointCreate(
                id_conjunto="set-a",
                id_equipo="device-a",
                id_residente="resident-a",
                extension="100",
                transport="udp",
            )

    def test_endpoint_create_requires_resident(self):
        with self.assertRaises(ValidationError):
            EndpointCreate(
                id_conjunto="set-a",
                id_equipo="device-a",
                transport="udp",
            )

    def test_endpoint_create_only_accepts_k_separator(self):
        with self.assertRaises(ValidationError):
            EndpointCreate(
                id_conjunto="set-a",
                id_residente="resident-a",
                separator="Z",
                transport="udp",
            )

    def test_internal_endpoint_requires_four_digit_extension(self):
        endpoint = InternalEndpointCreate(
            extension="0001",
            id_equipo="device-a",
            transport="udp",
        )
        self.assertEqual(endpoint.extension, "0001")

        with self.assertRaises(ValidationError):
            InternalEndpointCreate(
                extension="100",
                id_equipo="device-a",
                transport="udp",
            )

    def test_endpoint_update_can_clear_equipment(self):
        endpoint = EndpointUpdate(id_equipo=None)

        self.assertIn("id_equipo", endpoint.model_fields_set)
        self.assertIsNone(endpoint.id_equipo)

    def test_resident_create_normalizes_names(self):
        resident = ResidentCreate(
            id_conjunto="set-a",
            id_residente="resident-a",
            nombres="  Ana   María ",
            apellidos=" López ",
        )

        self.assertEqual(resident.nombres, "Ana María")
        self.assertEqual(resident.apellidos, "López")

    def test_endpoint_update_uses_resident_reference_not_personal_fields(self):
        endpoint = EndpointUpdate(id_residente="resident-b")

        self.assertEqual(endpoint.id_residente, "resident-b")
        with self.assertRaises(ValidationError):
            EndpointUpdate(name="Ana")

    def test_resident_update_can_clear_housing_unit(self):
        resident = ResidentUpdate(id_unidad_habitacional=None)

        self.assertIn("id_unidad_habitacional", resident.model_fields_set)
        self.assertIsNone(resident.id_unidad_habitacional)

    def test_resident_update_rejects_empty_patch(self):
        with self.assertRaises(ValidationError):
            ResidentUpdate()


if __name__ == "__main__":
    unittest.main()
