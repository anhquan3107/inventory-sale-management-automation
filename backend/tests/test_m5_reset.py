from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from utils.scripts.reset_to_m5 import reset_to_m5


class M5ResetTests(unittest.TestCase):
    def database(self):
        db = Mock()
        db.get_bind.return_value.dialect.name = "postgresql"
        db.get_bind.return_value.dialect.identifier_preparer.quote.side_effect = lambda name: f'"{name}"'
        db.scalar.return_value = SimpleNamespace(id=7, username="admin")
        return db

    def test_missing_admin_does_not_delete(self):
        db = self.database()
        db.scalar.return_value = None
        with self.assertRaisesRegex(ValueError, "Seed an active admin"):
            reset_to_m5(db, {})
        db.execute.assert_not_called()

    def test_import_failure_rolls_back_reset(self):
        db = self.database()
        with patch("utils.scripts.reset_to_m5.import_m5", side_effect=ValueError("bad data")):
            with self.assertRaisesRegex(ValueError, "bad data"):
                reset_to_m5(db, {})
        db.rollback.assert_called_once()
        db.commit.assert_not_called()

    def test_reset_preserves_user_table_and_migration_state(self):
        db = self.database()
        with patch("utils.scripts.reset_to_m5.import_m5", return_value={"created": True}) as importer:
            result = reset_to_m5(db, {"version": "test"})
        statement = str(db.execute.call_args_list[0].args[0])
        self.assertNotIn('"daily_demand"', statement)
        self.assertNotIn('"m5_prices"', statement)
        self.assertIn("RESTART IDENTITY", statement)
        self.assertNotIn('"users"', statement)
        self.assertNotIn("alembic_version", statement)
        self.assertNotIn("CASCADE", statement)
        self.assertEqual(result["retained_admin"], "admin")
        importer.assert_called_once_with(db, {"version": "test"})

    def test_non_postgres_reset_is_refused(self):
        db = self.database()
        db.get_bind.return_value.dialect.name = "sqlite"
        with self.assertRaisesRegex(ValueError, "requires PostgreSQL"):
            reset_to_m5(db, {})
        db.execute.assert_not_called()
