"""Explainable learner disengagement risk scoring from observed cohort activity.

This MVP scorer uses explicit, inspectable feature weights rather than synthetic
training labels. Replace it with an outcome-trained model once intervention and
learner outcome data have been collected and validated.
"""

from __future__ import annotations

MODEL_VERSION = "engagement-rules-v2"

FEATURE_NAMES = (
    "attendance_rate",
    "recent_attendance_rate",
    "attendance_trend_delta",
    "consecutive_missed",
    "late_ratio",
    "avg_participation",
    "milestone_completion_rate",
    "engagement_score",
)


def classify_risk_level(risk_score: float) -> str:
    if risk_score >= 65.0:
        return "HIGH"
    if risk_score >= 35.0:
        return "MEDIUM"
    return "LOW"


def explain_risk_factors(features: dict[str, float], *, has_milestones: bool) -> tuple[list[str], list[str]]:
    indicators: list[str] = []
    actions: list[str] = []

    if features["attendance_trend_delta"] <= -20.0:
        indicators.append(
            f"Attendance reduced by {abs(features['attendance_trend_delta']):.1f}% compared with earlier sessions."
        )
        actions.append("Contact the learner to understand recent barriers to attendance.")
    if features["consecutive_missed"] >= 2:
        indicators.append(f"Missed {int(features['consecutive_missed'])} consecutive sessions.")
        actions.append("Arrange a check-in and agree on a catch-up plan.")
    if features["attendance_rate"] < 65.0:
        indicators.append(f"Attendance is {features['attendance_rate']:.1f}%.")
        actions.append("Review attendance expectations and identify support needed to re-engage.")
    if features["avg_participation"] < 45.0:
        indicators.append(f"Participation averages {features['avg_participation']:.1f}/100.")
        actions.append("Ask the learner about barriers to participation and offer guided support.")
    if has_milestones and features["milestone_completion_rate"] < 50.0:
        indicators.append(f"Milestone completion is {features['milestone_completion_rate']:.1f}%.")
        actions.append("Break the next milestone into smaller steps with a trainer check-in.")
    if not indicators:
        indicators.append("Recorded attendance, participation, and progress are currently on track.")
        actions.append("Continue regular encouragement and progress feedback.")
    return indicators, list(dict.fromkeys(actions))


def score_learner_risk(
    features: dict[str, float],
    *,
    recorded_sessions_count: int,
    has_milestones: bool,
) -> dict:
    """Return a 0–100 heuristic risk score and human-readable explanation."""
    if recorded_sessions_count == 0:
        return {
            "risk_score": 0.0,
            "risk_level": "LOW",
            "indicators": ["Insufficient session history to estimate disengagement risk."],
            "recommended_actions": ["Continue monitoring after published sessions are completed."],
            "model_version": MODEL_VERSION,
        }

    attendance_component = (100 - features["attendance_rate"]) * 0.30
    declining_component = min(20.0, max(0.0, -features["attendance_trend_delta"]) * 0.40)
    missed_component = min(20.0, features["consecutive_missed"] * 5.0)
    participation_component = (100 - features["avg_participation"]) * 0.15
    milestone_component = (100 - features["milestone_completion_rate"]) * (0.10 if has_milestones else 0.0)
    late_component = min(5.0, features["late_ratio"] * 0.05)
    engagement_component = (100 - features["engagement_score"]) * 0.10
    risk_score = round(min(100.0, max(0.0, sum((
        attendance_component,
        declining_component,
        missed_component,
        participation_component,
        milestone_component,
        late_component,
        engagement_component,
    )))), 1)
    indicators, actions = explain_risk_factors(features, has_milestones=has_milestones)
    return {
        "risk_score": risk_score,
        "risk_level": classify_risk_level(risk_score),
        "indicators": indicators,
        "recommended_actions": actions,
        "model_version": MODEL_VERSION,
    }
