import unittest
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError

from routers.panel_auth import (
    SESSION_TTL_SECONDS,
    PanelUserCreate,
    can_access_panel_route,
    create_session_token,
    hash_password,
    read_session_user_id,
    require_complex_scope,
    verify_password,
)


class PanelAuthTests(unittest.TestCase):
    def test_password_hash_verifies_only_the_original_password(self):
        password_hash = hash_password("a-long-initial-password")

        self.assertTrue(verify_password("a-long-initial-password", password_hash))
        self.assertFalse(verify_password("different-password", password_hash))

    def test_session_token_is_signed_and_expires(self):
        with patch("routers.panel_auth.API_TOKEN", "test-api-token-for-session"):
            token = create_session_token(17, now=100)

            self.assertEqual(read_session_user_id(token, now=101), 17)
            self.assertIsNone(
                read_session_user_id(token, now=100 + SESSION_TTL_SECONDS),
            )
            self.assertIsNone(
                read_session_user_id(f"{token}tampered", now=101),
            )

    def test_equipment_user_requires_one_assigned_complex(self):
        user = PanelUserCreate(
            username="Equipment.User",
            password="a-long-initial-password",
            role="equipos",
            id_conjunto="set-a",
        )
        self.assertEqual(user.username, "equipment.user")

        with self.assertRaises(ValidationError):
            PanelUserCreate(
                username="equipment.user",
                password="a-long-initial-password",
                role="equipos",
            )

    def test_equipment_profile_only_accesses_equipment_and_complex_list(self):
        self.assertTrue(
            can_access_panel_route("equipos", "GET", "/complex/list"),
        )
        self.assertTrue(
            can_access_panel_route("equipos", "POST", "/endpoints/equipos"),
        )
        self.assertFalse(
            can_access_panel_route("equipos", "GET", "/endpoints/residentes"),
        )
        self.assertTrue(
            can_access_panel_route("admin", "GET", "/endpoints/residentes"),
        )

    def test_equipment_profile_cannot_cross_its_assigned_complex(self):
        user = {"role": "equipos", "id_conjunto": "set-a"}

        require_complex_scope(user, "set-a")
        with self.assertRaises(HTTPException) as error:
            require_complex_scope(user, "set-b")
        self.assertEqual(error.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
