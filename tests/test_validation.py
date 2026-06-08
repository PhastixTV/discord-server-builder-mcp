import unittest

from discord_builder.validation import validate_blueprint


class ValidationTests(unittest.TestCase):
    def test_blocks_administrator_permissions_by_default(self):
        result = validate_blueprint(
            {
                "version": 1,
                "roles": [{"name": "Admin", "permissions": ["administrator"]}],
                "categories": [],
            }
        )

        self.assertFalse(result.ok)
        self.assertTrue(any("Administrator permission" in message.message for message in result.errors))

    def test_allows_admin_only_when_blueprint_and_command_allow_it(self):
        blueprint = {
            "version": 1,
            "safety": {"allow_admin_roles": True},
            "roles": [{"name": "Admin", "permissions": ["administrator"]}],
            "categories": [],
        }

        self.assertFalse(validate_blueprint(blueprint).ok)
        self.assertTrue(validate_blueprint(blueprint, allow_admin=True).ok)

    def test_rejects_duplicate_channel_names(self):
        result = validate_blueprint(
            {
                "version": 1,
                "roles": [],
                "categories": [
                    {
                        "name": "One",
                        "channels": [
                            {"name": "general", "type": "text"},
                            {"name": "general", "type": "text"},
                        ],
                    }
                ],
            }
        )

        self.assertFalse(result.ok)
        self.assertTrue(any("Duplicate channel name" in message.message for message in result.errors))


if __name__ == "__main__":
    unittest.main()
