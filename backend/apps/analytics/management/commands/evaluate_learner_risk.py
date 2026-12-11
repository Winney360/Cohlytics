from django.core.management.base import BaseCommand

from apps.analytics.services import evaluate_and_save_cohort_risk
from apps.cohorts.models import Cohort


class Command(BaseCommand):
    help = "Refresh stored learner risk snapshots for active organizations."

    def handle(self, *args, **options):
        cohort_count = snapshot_count = 0
        cohorts = Cohort.objects.filter(
            organization__subscription__enabled_modules__risk_prediction=True,
        ).exclude(status=Cohort.Status.PLANNED).select_related(
            "organization", "program"
        )
        for cohort in cohorts.iterator():
            snapshots = evaluate_and_save_cohort_risk(
                organization=cohort.organization, cohort=cohort
            )
            cohort_count += 1
            snapshot_count += len(snapshots)
        self.stdout.write(self.style.SUCCESS(
            f"Evaluated {cohort_count} cohorts; stored {snapshot_count} learner snapshots."
        ))
