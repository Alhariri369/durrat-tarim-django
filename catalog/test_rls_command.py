"""Unit tests for the harden_postgres_rls management command."""

from __future__ import annotations

from io import StringIO
from unittest.mock import MagicMock, patch

from django.core.management import call_command
from django.test import SimpleTestCase


def _make_fake_postgres_connection(
    *,
    tables: list[str],
    existing_roles: list[str],
    can_alter_postgres_role: bool = True,
):
    """Build a mocked PostgreSQL connection that records executed SQL."""
    executed: list[tuple[str, object | None]] = []
    fetchone_results = [(1,)] if can_alter_postgres_role else [None]
    fetchall_results = [
        [(table,) for table in tables],
        [(role,) for role in existing_roles],
    ]

    cursor = MagicMock()

    def _execute(sql: str, params=None):
        executed.append((sql, params))

    cursor.execute.side_effect = _execute
    cursor.fetchall.side_effect = fetchall_results
    cursor.fetchone.side_effect = fetchone_results

    cursor_cm = MagicMock()
    cursor_cm.__enter__.return_value = cursor
    cursor_cm.__exit__.return_value = False

    fake_conn = MagicMock()
    fake_conn.vendor = "postgresql"
    fake_conn.ops.quote_name.side_effect = lambda name: f'"{name.replace(chr(34), chr(34) * 2)}"'
    fake_conn.cursor.return_value = cursor_cm

    return fake_conn, executed


def _noop_atomic():
    cm = MagicMock()
    cm.__enter__.return_value = None
    cm.__exit__.return_value = False
    return cm


class HardenPostgresRlsCommandTests(SimpleTestCase):
    def test_noop_on_sqlite_backend(self):
        out = StringIO()
        call_command("harden_postgres_rls", stdout=out)
        self.assertIn("Skipping RLS hardening on non-PostgreSQL backend (sqlite)", out.getvalue())

    def test_noop_on_other_non_postgres_vendor(self):
        fake_conn = MagicMock()
        fake_conn.vendor = "mysql"
        out = StringIO()

        with patch("catalog.management.commands.harden_postgres_rls.connection", fake_conn):
            call_command("harden_postgres_rls", stdout=out)

        self.assertIn("mysql", out.getvalue())
        fake_conn.cursor.assert_not_called()

    def test_postgres_enables_rls_and_revokes_all_supabase_roles(self):
        fake_conn, executed = _make_fake_postgres_connection(
            tables=["catalog_product", "django_migrations"],
            existing_roles=["anon", "authenticated"],
            can_alter_postgres_role=True,
        )
        out = StringIO()

        with (
            patch("catalog.management.commands.harden_postgres_rls.connection", fake_conn),
            patch(
                "catalog.management.commands.harden_postgres_rls.transaction.atomic",
                side_effect=_noop_atomic,
            ),
        ):
            call_command("harden_postgres_rls", stdout=out)

        sql_statements = [sql for sql, _ in executed]
        self.assertIn(
            'ALTER TABLE "public"."catalog_product" ENABLE ROW LEVEL SECURITY',
            sql_statements,
        )
        self.assertIn(
            'ALTER TABLE "public"."django_migrations" ENABLE ROW LEVEL SECURITY',
            sql_statements,
        )
        self.assertIn(
            'REVOKE ALL ON ALL TABLES IN SCHEMA public FROM "anon", "authenticated"',
            sql_statements,
        )
        self.assertIn(
            'REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM "anon", "authenticated"',
            sql_statements,
        )
        self.assertIn(
            'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM "anon", "authenticated"',
            sql_statements,
        )
        self.assertIn(
            'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM "anon", "authenticated"',
            sql_statements,
        )
        self.assertIn(
            'ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public REVOKE ALL ON TABLES FROM "anon", "authenticated"',
            sql_statements,
        )
        self.assertIn(
            'ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public REVOKE ALL ON SEQUENCES FROM "anon", "authenticated"',
            sql_statements,
        )
        self.assertIn("Enabled RLS on 2 public table(s).", out.getvalue())
        self.assertIn("anon, authenticated", out.getvalue())

    def test_postgres_handles_missing_anon_and_authenticated_roles(self):
        fake_conn, executed = _make_fake_postgres_connection(
            tables=["catalog_product"],
            existing_roles=[],
        )
        out = StringIO()

        with (
            patch("catalog.management.commands.harden_postgres_rls.connection", fake_conn),
            patch(
                "catalog.management.commands.harden_postgres_rls.transaction.atomic",
                side_effect=_noop_atomic,
            ),
        ):
            call_command("harden_postgres_rls", stdout=out)

        sql_statements = [sql for sql, _ in executed]
        self.assertIn(
            'ALTER TABLE "public"."catalog_product" ENABLE ROW LEVEL SECURITY',
            sql_statements,
        )
        self.assertFalse(any(sql.startswith("REVOKE ALL") for sql in sql_statements))
        self.assertFalse(any(sql.startswith("ALTER DEFAULT PRIVILEGES") for sql in sql_statements))
        self.assertIn("Skipping privilege revocation", out.getvalue())

    def test_postgres_handles_partial_roles_and_missing_postgres_role_membership(self):
        fake_conn, executed = _make_fake_postgres_connection(
            tables=["catalog_category"],
            existing_roles=["authenticated"],
            can_alter_postgres_role=False,
        )
        out = StringIO()

        with (
            patch("catalog.management.commands.harden_postgres_rls.connection", fake_conn),
            patch(
                "catalog.management.commands.harden_postgres_rls.transaction.atomic",
                side_effect=_noop_atomic,
            ),
        ):
            call_command("harden_postgres_rls", stdout=out)

        sql_statements = [sql for sql, _ in executed]
        self.assertIn(
            'REVOKE ALL ON ALL TABLES IN SCHEMA public FROM "authenticated"',
            sql_statements,
        )
        self.assertIn(
            'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM "authenticated"',
            sql_statements,
        )
        self.assertFalse(any("FOR ROLE postgres" in sql for sql in sql_statements))
        self.assertIn("Skipped missing role(s): anon.", out.getvalue())
        self.assertIn("Skipping FOR ROLE postgres default privileges", out.getvalue())

    def test_postgres_handles_zero_tables_and_quotes_identifiers(self):
        fake_conn, executed = _make_fake_postgres_connection(
            tables=[],
            existing_roles=["anon", "authenticated"],
            can_alter_postgres_role=True,
        )
        out = StringIO()

        with (
            patch("catalog.management.commands.harden_postgres_rls.connection", fake_conn),
            patch(
                "catalog.management.commands.harden_postgres_rls.transaction.atomic",
                side_effect=_noop_atomic,
            ),
        ):
            call_command("harden_postgres_rls", stdout=out)

        sql_statements = [sql for sql, _ in executed]
        self.assertFalse(any(sql.startswith("ALTER TABLE") for sql in sql_statements))
        self.assertIn("Enabled RLS on 0 public table(s).", out.getvalue())

        # Table name with special characters is safely double-quoted
        fake_conn2, executed2 = _make_fake_postgres_connection(
            tables=['weird"table'],
            existing_roles=[],
        )
        with (
            patch("catalog.management.commands.harden_postgres_rls.connection", fake_conn2),
            patch(
                "catalog.management.commands.harden_postgres_rls.transaction.atomic",
                side_effect=_noop_atomic,
            ),
        ):
            call_command("harden_postgres_rls", stdout=StringIO())

        self.assertIn(
            'ALTER TABLE "public"."weird""table" ENABLE ROW LEVEL SECURITY',
            [sql for sql, _ in executed2],
        )

    def test_postgres_command_is_idempotent_across_repeated_runs(self):
        for _ in range(2):
            fake_conn, executed = _make_fake_postgres_connection(
                tables=["catalog_product"],
                existing_roles=["anon", "authenticated"],
                can_alter_postgres_role=True,
            )
            out = StringIO()
            with (
                patch("catalog.management.commands.harden_postgres_rls.connection", fake_conn),
                patch(
                    "catalog.management.commands.harden_postgres_rls.transaction.atomic",
                    side_effect=_noop_atomic,
                ),
            ):
                call_command("harden_postgres_rls", stdout=out)

            sql_statements = [sql for sql, _ in executed]
            self.assertEqual(len([s for s in sql_statements if s.startswith("ALTER TABLE")]), 1)
            self.assertEqual(len([s for s in sql_statements if s.startswith("REVOKE ALL")]), 2)
            self.assertEqual(
                len([s for s in sql_statements if s.startswith("ALTER DEFAULT PRIVILEGES")]),
                4,
            )
