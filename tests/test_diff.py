import unittest

from discord_builder.diff import build_plan


class DiffTests(unittest.TestCase):
    def test_preview_creates_missing_resources(self):
        plan = build_plan(
            {"version": 1, "roles": [], "categories": []},
            {
                "version": 1,
                "roles": [{"name": "Member", "permissions": []}],
                "categories": [{"name": "Community", "channels": [{"name": "general", "type": "text"}]}],
            },
        )

        self.assertEqual([operation.action for operation in plan], ["create", "create", "create"])
        self.assertEqual([operation.resource for operation in plan], ["role", "category", "channel"])

    def test_deletes_only_when_blueprint_requests_deletion(self):
        current = {
            "version": 1,
            "roles": [{"name": "Old", "permissions": []}],
            "categories": [{"name": "Old Cat", "channels": [{"name": "old", "type": "text"}]}],
        }
        desired = {"version": 1, "roles": [], "categories": []}

        self.assertFalse(any(operation.action == "delete" for operation in build_plan(current, desired)))

        desired["safety"] = {"delete_unknown_channels": True, "delete_unknown_roles": True}
        plan = build_plan(current, desired)

        self.assertTrue(any(operation.action == "delete" and operation.resource == "role" for operation in plan))
        self.assertTrue(any(operation.action == "delete" and operation.resource == "channel" for operation in plan))


if __name__ == "__main__":
    unittest.main()
