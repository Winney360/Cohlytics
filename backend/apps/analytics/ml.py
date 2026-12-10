"""
Scikit-learn learner disengagement risk prediction model.

Features (7 behavioral signals per learner within a cohort):
1. attendance_rate (0..100): overall percentage of applicable sessions attended.
2. recent_attendance_rate (0..100): attendance rate across the last 3 sessions.
3. attendance_trend_delta (-100..100): recent_attendance_rate - earlier_attendance_rate.
4. consecutive_missed (0..N): trailing consecutive missed/absent sessions.
5. late_ratio (0..100): percentage of applicable sessions marked late.
6. avg_participation (0..100): average participation score (50.0 neutral if unrecorded).
7. milestone_completion_rate (0..100): weighted milestone completion (or attendance_rate if no milestones).
"""

from __future__ import annotations

from functools import lru_cache

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

MODEL_VERSION = "logreg-v1"

FEATURE_NAMES = (
    "attendance_rate",
    "recent_attendance_rate",
    "attendance_trend_delta",
    "consecutive_missed",
    "late_ratio",
    "avg_participation",
    "milestone_completion_rate",
)

# Domain-calibrated synthetic learner profiles: (features..., is_high_risk)
_CALIBRATION_DATA = np.array(
    [
        # Low-risk engaged learners (label = 0)
        [95.0, 100.0, 8.0, 0.0, 5.0, 88.0, 90.0, 0],
        [90.0, 90.0, 0.0, 0.0, 10.0, 80.0, 85.0, 0],
        [85.0, 100.0, 15.0, 0.0, 0.0, 75.0, 80.0, 0],
        [82.0, 80.0, -3.0, 0.0, 10.0, 72.0, 75.0, 0],
        [78.0, 85.0, 10.0, 0.0, 15.0, 68.0, 70.0, 0],
        [100.0, 100.0, 0.0, 0.0, 0.0, 95.0, 100.0, 0],
        [75.0, 75.0, 0.0, 1.0, 10.0, 65.0, 60.0, 0],
        [80.0, 70.0, -15.0, 0.0, 20.0, 62.0, 70.0, 0],
        [88.0, 90.0, 5.0, 0.0, 5.0, 55.0, 80.0, 0],
        [74.0, 75.0, 0.0, 1.0, 15.0, 60.0, 65.0, 0],
        # At-risk / disengaging learners (label = 1)
        [30.0, 0.0, -50.0, 3.0, 10.0, 25.0, 20.0, 1],
        [45.0, 0.0, -60.0, 3.0, 15.0, 30.0, 25.0, 1],
        [50.0, 33.3, -33.3, 2.0, 20.0, 35.0, 30.0, 1],
        [40.0, 33.3, -20.0, 2.0, 25.0, 20.0, 10.0, 1],
        [20.0, 0.0, -40.0, 4.0, 0.0, 15.0, 0.0, 1],
        [55.0, 33.3, -45.0, 2.0, 25.0, 40.0, 35.0, 1],
        [60.0, 33.3, -40.0, 2.0, 30.0, 35.0, 40.0, 1],
        [35.0, 0.0, -50.0, 3.0, 20.0, 45.0, 25.0, 1],
        [65.0, 60.0, -15.0, 1.0, 25.0, 50.0, 55.0, 1],
        [52.0, 33.3, -30.0, 2.0, 35.0, 38.0, 30.0, 1],
    ],
    dtype=float,
)


@lru_cache(maxsize=1)
def get_risk_model() -> Pipeline:
    """Build and cache the calibrated scikit-learn risk scoring pipeline."""
    X = _CALIBRATION_DATA[:, :-1]
    y = _CALIBRATION_DATA[:, -1].astype(int)
    pipeline = Pipeline(
        [
            ("scaler", StandardScaler()),
            ("clf", LogisticRegression(C=0.45, random_state=42)),
        ]
    )
    pipeline.fit(X, y)
    return pipeline


def classify_risk_level(risk_score: float) -> str:
    if risk_score >= 65.0:
        return "HIGH"
    if risk_score >= 35.0:
        return "MEDIUM"
    return "LOW"


def explain_risk_factors(features: dict[str, float], *, has_milestones: bool) -> tuple[list[str], list[str]]:
    """Produce human-readable indicators and actionable trainer recommendations."""
    indicators: list[str] = []
    actions: list[str] = []

    if features["attendance_trend_delta"] <= -20.0:
        indicators.append(
            f"Attendance declining (recent {features['recent_attendance_rate']:.1f}% vs "
            f"trend delta {features['attendance_trend_delta']:+.1f}%)"
        )
        actions.append("Schedule a 1:1 check-in to identify recent blockers.")

    if features["consecutive_missed"] >= 2:
        missed = int(features["consecutive_missed"])
        indicators.append(f"{missed} consecutive missed sessions")
        actions.append("Send an immediate follow-up with missed session recordings/notes.")

    if features["attendance_rate"] < 65.0:
        indicators.append(f"Low overall attendance ({features['attendance_rate']:.1f}%)")
        if "Schedule a 1:1 check-in to identify recent blockers." not in actions:
            actions.append("Review attendance expectations and agree on a catch-up plan.")

    if features["late_ratio"] >= 30.0:
        indicators.append(f"Frequent late arrivals ({features['late_ratio']:.1f}% of sessions)")
        actions.append("Check schedule conflicts affecting punctual session attendance.")

    if features["avg_participation"] < 45.0:
        indicators.append(f"Low session participation ({features['avg_participation']:.1f}/100)")
        actions.append("Pair learner with a peer group or assign targeted guided exercises.")

    if has_milestones and features["milestone_completion_rate"] < 50.0:
        indicators.append(
            f"Behind on milestones ({features['milestone_completion_rate']:.1f}% completed)"
        )
        actions.append("Break upcoming milestone into smaller deliverables with mentor check-ins.")

    if not indicators:
        indicators.append("Engagement and attendance metrics are on track.")
        actions.append("Continue regular encouragement and progress feedback.")

    return indicators, actions


def score_learner_risk(
    features: dict[str, float],
    *,
    recorded_sessions_count: int,
    has_milestones: bool,
) -> dict:
    """
    Score a learner's disengagement risk (0..100) using scikit-learn LogisticRegression.
    """
    if recorded_sessions_count == 0:
        return {
            "risk_score": 0.0,
            "risk_level": "LOW",
            "indicators": ["Insufficient session attendance history yet."],
            "recommended_actions": ["Continue monitoring once sessions are recorded."],
            "model_version": MODEL_VERSION,
        }

    vector = np.array([[features[name] for name in FEATURE_NAMES]], dtype=float)
    prob_at_risk = float(get_risk_model().predict_proba(vector)[0][1])
    risk_score = round(prob_at_risk * 100.0, 1)
    risk_level = classify_risk_level(risk_score)
    indicators, recommended_actions = explain_risk_factors(
        features, has_milestones=has_milestones
    )

    return {
        "risk_score": risk_score,
        "risk_level": risk_level,
        "indicators": indicators,
        "recommended_actions": recommended_actions,
        "model_version": MODEL_VERSION,
    }
