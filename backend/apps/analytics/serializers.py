from rest_framework import serializers

from apps.analytics.models import Intervention, LearnerRiskSnapshot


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
    total_learners = serializers.IntegerField()
    total_sessions = serializers.IntegerField()
    avg_attendance_rate = serializers.FloatField()
    completion_rate = serializers.FloatField()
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


class GroupAnalyticsResponseSerializer(serializers.Serializer):
    group = serializers.DictField()
    summary = serializers.DictField()
    attendance_trend = serializers.ListField(child=serializers.DictField())
    learners = serializers.ListField(child=serializers.DictField())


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


class InterventionSerializer(serializers.ModelSerializer):
    cohort_name = serializers.CharField(source="cohort.name", read_only=True)
    learner_email = serializers.EmailField(source="learner.email", read_only=True)
    assigned_trainer_email = serializers.EmailField(source="assigned_trainer.email", read_only=True)

    class Meta:
        model = Intervention
        fields = (
            "id", "cohort", "cohort_name", "learner", "learner_email", "risk_snapshot",
            "assigned_trainer", "assigned_trainer_email", "created_by", "status", "notes",
            "outcome", "contacted_at", "resolved_at", "created_at", "updated_at",
        )
        read_only_fields = (
            "id", "cohort_name", "learner_email", "assigned_trainer", "assigned_trainer_email",
            "created_by", "contacted_at", "resolved_at", "created_at", "updated_at",
        )

    def validate(self, attrs):
        cohort = attrs.get("cohort", getattr(self.instance, "cohort", None))
        learner = attrs.get("learner", getattr(self.instance, "learner", None))
        snapshot = attrs.get("risk_snapshot", getattr(self.instance, "risk_snapshot", None))
        organization = self.context["organization"]
        if cohort.organization_id != organization.id:
            raise serializers.ValidationError({"cohort": "Cohort must belong to the active organization."})
        if not cohort.enrollments.filter(learner=learner, status="active").exists():
            raise serializers.ValidationError({"learner": "Learner must be actively enrolled in this cohort."})
        if snapshot and (snapshot.organization_id != organization.id or snapshot.cohort_id != cohort.id or snapshot.learner_id != learner.id):
            raise serializers.ValidationError({"risk_snapshot": "Risk evaluation must match this learner and cohort."})
        request = self.context.get("request")
        if request and request.user.is_authenticated:
            from apps.accounts.models import Membership
            from apps.common.assignments import assigned_full_cohort_ids, assigned_group_ids
            membership = Membership.objects.filter(user=request.user, organization=organization, is_active=True).first()
            assigned = cohort.id in assigned_full_cohort_ids(user=request.user, organization=organization)
            if not assigned and membership and membership.role == Membership.Role.TRAINER:
                assigned_groups = assigned_group_ids(user=request.user, organization=organization)
                assigned = cohort.enrollments.filter(learner=learner, group_id__in=assigned_groups, status="active").exists()
            if membership and membership.role == Membership.Role.TRAINER and not assigned:
                raise serializers.ValidationError({"cohort": "You are not assigned to this cohort."})
        return attrs
