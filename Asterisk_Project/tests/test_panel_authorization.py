import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from routers.endpoints.apis import router as endpoints_router
from routers.panel_auth import get_current_panel_user
from routers.utils import verify_api_key


class PanelAuthorizationTests(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(endpoints_router)
        app.dependency_overrides[verify_api_key] = lambda: None
        app.dependency_overrides[get_current_panel_user] = lambda: {
            "id": 7,
            "username": "equipment.user",
            "role": "equipos",
            "id_conjunto": "set-a",
            "nombre_conjunto": "Conjunto A",
        }
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()

    def test_equipment_profile_cannot_open_resident_monitoring_routes(self):
        response = self.client.get("/endpoints/monitor")

        self.assertEqual(response.status_code, 403)

    def test_equipment_profile_cannot_query_another_complex(self):
        response = self.client.get(
            "/endpoints/equipos",
            params={"id_conjunto": "set-b"},
        )

        self.assertEqual(response.status_code, 403)

    def test_equipment_profile_cannot_create_equipment_in_another_complex(self):
        response = self.client.post(
            "/endpoints/equipos",
            json={
                "id_equipo": "device-1",
                "id_conjunto": "set-b",
                "nombre": "Teléfono",
                "detalle": None,
            },
        )

        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()
