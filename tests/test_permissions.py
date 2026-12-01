import unittest

from core.permissions import PermissionLevel, is_authorized


class PermissionTests(unittest.TestCase):

    def test_independent_action_allowed(self):
        self.assertTrue(
            is_authorized(PermissionLevel.INDEPENDENT)
        )

    def test_confirmation_required(self):
        self.assertFalse(
            is_authorized(PermissionLevel.CONFIRM)
        )

    def test_explicit_approval_required(self):
        self.assertFalse(
            is_authorized(PermissionLevel.EXPLICIT_APPROVAL)
        )

    def test_approved_action_allowed(self):
        self.assertTrue(
            is_authorized(
                PermissionLevel.EXPLICIT_APPROVAL,
                approved=True
            )
        )

    def test_unknown_permission_rejected(self):
        self.assertFalse(is_authorized(99))


if __name__ == "__main__":
    unittest.main()