from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from dashboard.models import ErrorLog


class Command(BaseCommand):
    help = "Delete old ErrorLog entries to keep database storage bounded."

    def add_arguments(self, parser):
        parser.add_argument(
            "--days",
            type=int,
            default=30,
            help="Delete logs older than this many days (minimum: 1, default: 30).",
        )
        parser.add_argument(
            "--resolved-only",
            action="store_true",
            help="Only delete logs that have been marked as resolved.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Show how many logs would be deleted without modifying the database.",
        )

    def handle(self, *args, **options):
        days = options["days"]
        if days < 1:
            raise CommandError("--days must be at least 1.")

        cutoff = timezone.now() - timedelta(days=days)
        qs = ErrorLog.objects.filter(created_at__lt=cutoff)
        if options["resolved_only"]:
            qs = qs.filter(resolved=True)

        count = qs.count()
        if options["dry_run"]:
            self.stdout.write(
                f"[dry-run] Would delete {count} error log(s) older than {days} day(s)."
            )
            return

        deleted, _ = qs.delete()
        self.stdout.write(
            self.style.SUCCESS(
                f"Deleted {deleted} error log(s) older than {days} day(s)."
            )
        )
