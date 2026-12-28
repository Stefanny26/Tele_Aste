import unittest

from routers.endpoints.apis import _endpoint_matches_complex_id


class CallRoutingPolicyTests(unittest.TestCase):
    def test_accepts_endpoint_id_matching_its_complex_and_extension(self):
        self.assertTrue(
            _endpoint_matches_complex_id(
                {
                    "id_cliente": "0002K0002",
                    "id_hex": "0002",
                    "extension": "0002",
                },
            ),
        )

    def test_rejects_endpoint_with_another_complex_prefix(self):
        self.assertFalse(
            _endpoint_matches_complex_id(
                {
                    "id_cliente": "0001K9904",
                    "id_hex": "0002",
                    "extension": "9904",
                },
            ),
        )

    def test_rejects_legacy_or_malformed_endpoint_ids(self):
        self.assertFalse(
            _endpoint_matches_complex_id(
                {
                    "id_cliente": "100",
                    "id_hex": "0002",
                    "extension": "100",
                },
            ),
        )


if __name__ == "__main__":
    unittest.main()
