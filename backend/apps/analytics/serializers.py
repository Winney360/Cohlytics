from rest_framework import serializers

from apps.analytics.models import LearnerRiskSnapshot


class CohortRollupSerializer(serializers.Serializer):
    cohort_id = serializers.IntegerField()
    cohort_name = serializers.CharField()
    program_name = serializers.CharField()
    status = serializers.CharField()
    learners_count = serializers.IntegerField()
    avg_attendance_rate = serializers.FloatField()
    avg_overall_progress = serializers.FloatField()
    high_risk_count = serializers.IntegerField()


class OrganizationOverviewSerializer(serializers.Serializer):
    total_programs = serializers.IntegerField()
    total_cohorts = serializers.IntegerField()
    active_cohorts = serializers.IntegerField()
    total_enrollments = serializers.IntegerField()
    total_sessions = serializers.IntegerField()
    avg_attendance_rate = serializers.FloatField()
    avg_participation = serializers.FloatField(allow_null=True)
    high_risk_learners_count = serializers.IntegerField()
    cohort_summaries = CohortRollupSerializer(many=True)


class CohortMetaSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    program_id = serializers.IntegerField()
    program_name = serializers.CharField()
    status = serializers.CharField()
    start_date = serializers.DateField(allow_null=True)
    end_date = serializers.DateField(allow_null=True)


class CohortSummaryStatsSerializer(serializers.Serializer):
    learners_total = serializers.IntegerField()
    sessions_total = serializers.IntegerField()
    sessions_completed = serializers.IntegerField()
    avg_attendance_rate = serializers.FloatField()
    avg_participation = serializers.FloatField(allow_null=True)
    avg_overall_progress = serializers.FloatField()
    participation_distribution = serializers.DictField(child=serializers.IntegerField())
    risk_summary = serializers.DictField(child=serializers.IntegerField())


class SessionAttendanceTrendSerializer(serializers.Serializer):
    session_id = serializers.IntegerField()
    title = serializers.CharField()
    session_date = serializers.DateField()
    status = serializers.CharField()
    expected_learners = serializers.IntegerField()
    present_count = serializers.IntegerField()
    late_count = serializers.IntegerField()
    absent_count = serializers.IntegerField()
    excused_count = serializers.IntegerField()
    attendance_rate = serializers.FloatField()
    avg_participation = serializers.FloatField(allow_null=True)


class TrainerReportSerializer(serializers.Serializer):
    trainer_id = serializers.IntegerField()
    trainer_email = serializers.EmailField()
    trainer_name = serializers.CharField()
    sessions_count = serializers.IntegerField()
    avg_attendance_rate = serializers.FloatField()
    avg_participation = serializers.FloatField(allow_null=True)


class CohortAnalyticsResponseSerializer(serializers.Serializer):
    cohort = CohortMetaSerializer()
    summary = CohortSummaryStatsSerializer()
    attendance_trend = SessionAttendanceTrendSerializer(many=True)
    trainer_summary = TrainerReportSerializer(many=True)


class LearnerRiskPredictionSerializer(serializers.Serializer):
    cohort_id = serializers.IntegerField()
    cohort_name = serializers.CharField()
    learner_id = serializers.IntegerField()
    learner_email = serializers.EmailField()
    learner_name = serializers.CharField()
    risk_score = serializers.FloatField()
    risk_level = serializers.ChoiceField(choices=LearnerRiskSnapshot.RiskLevel.choices)
    indicators = serializers.ListField(child=serializers.CharField())
    recommended_actions = serializers.ListField(child=serializers.CharField())
    features = serializers.DictField(child=serializers.FloatField())
    model_version = serializers.CharField()


class LearnerRiskSnapshotSerializer(serializers.ModelSerializer):
    cohort_name = serializers.CharField(source="cohort.name", read_only=True)
    learner_email = serializers.EmailField(source="learner.email", read_only=True)

    class Meta:
        model = LearnerRiskSnapshot
        fields = (
            "id",
            "cohort",
            "cohort_name",
            "learner",
            "learner_email",
            "risk_score",
            "risk_level",
            "indicators",
            "recommended_actions",
            "features",
            "model_version",
            "evaluated_at",
        )
        read_only_fields = fields
