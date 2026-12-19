"""Idempotent management command to harden PostgreSQL/Supabase RLS and grants."""

from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import connection, transaction

SUPABASE_API_ROLES = ("anon", "authenticated")


class Command(BaseCommand):
    help = (
        "Enable Row Level Security on all public tables and revoke table/sequence "
        "privileges (including default privileges) from Supabase API roles "
        "(anon, authenticated). No-op on non-PostgreSQL backends."
    )

    def handle(self, *args, **options):
        if connection.vendor != "postgresql":
            self.stdout.write(
                f"Skipping RLS hardening on non-PostgreSQL backend ({connection.vendor})."
            )
            return

        quote_name = connection.ops.quote_name

        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT tablename FROM pg_tables "
                    "WHERE schemaname = 'public' "
                    "ORDER BY tablename"
                )
                tables = [row[0] for row in cursor.fetchall()]

                for table in tables:
                    cursor.execute(
                        f"ALTER TABLE {quote_name('public')}.{quote_name(table)} "
                        "ENABLE ROW LEVEL SECURITY"
                    )

                self.stdout.write(
                    self.style.SUCCESS(
                        f"Enabled RLS on {len(tables)} public table(s)."
                    )
                )

                placeholders = ", ".join(["%s"] * len(SUPABASE_API_ROLES))
                cursor.execute(
                    f"SELECT rolname FROM pg_roles "
                    f"WHERE rolname IN ({placeholders}) "
                    "ORDER BY rolname",
                    list(SUPABASE_API_ROLES),
                )
                existing_roles = [row[0] for row in cursor.fetchall()]
                missing_roles = [
                    role for role in SUPABASE_API_ROLES if role not in existing_roles
                ]

                if not existing_roles:
                    self.stdout.write(
                        "Skipping privilege revocation: neither 'anon' nor "
                        "'authenticated' role exists."
                    )
                    return

                roles_sql = ", ".join(quote_name(role) for role in existing_roles)

                cursor.execute(
                    f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {roles_sql}"
                )
                cursor.execute(
                    f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {roles_sql}"
                )
                cursor.execute(
                    "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
                    f"REVOKE ALL ON TABLES FROM {roles_sql}"
                )
                cursor.execute(
                    "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
                    f"REVOKE ALL ON SEQUENCES FROM {roles_sql}"
                )

                cursor.execute(
                    "SELECT 1 FROM pg_roles "
                    "WHERE rolname = 'postgres' "
                    "AND pg_has_role(current_user, 'postgres', 'MEMBER')"
                )
                can_alter_postgres_role = cursor.fetchone() is not None

                if can_alter_postgres_role:
                    cursor.execute(
                        "ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public "
                        f"REVOKE ALL ON TABLES FROM {roles_sql}"
                    )
                    cursor.execute(
                        "ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public "
                        f"REVOKE ALL ON SEQUENCES FROM {roles_sql}"
                    )
                else:
                    self.stdout.write(
                        "Skipping FOR ROLE postgres default privileges: "
                        "role 'postgres' is missing or current_user is not a member."
                    )

        role_list = ", ".join(existing_roles)
        if missing_roles:
            missing_list = ", ".join(missing_roles)
            self.stdout.write(
                f"Skipped missing role(s): {missing_list}."
            )
        self.stdout.write(
            self.style.SUCCESS(
                f"Revoked public table/sequence and default privileges from: {role_list}."
            )
        )
