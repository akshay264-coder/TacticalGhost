"""
Phase 10 Tests: Calibrated scikit-learn Shot-Threat (xG) Model & Validation Route.
"""

from __future__ import annotations

import math

from app.api.routes_cross_goal import get_xg_model_validation
from app.modules.xg_model import CalibratedShotThreatModel, get_default_xg_model


def test_xg_model_deterministic_bounds_and_validation_metrics():
    m1 = CalibratedShotThreatModel(random_state=42)
    m2 = CalibratedShotThreatModel(random_state=42)

    r1 = m1.get_validation_report()
    r2 = m2.get_validation_report()
    assert r1["roc_auc"] == r2["roc_auc"]
    assert r1["brier_score"] == r2["brier_score"]
    assert r1["training_source"] == "metrica_shots_plus_geometry_priors"
    assert r1["is_calibrated_probability"] is True
    assert r1["roc_auc"] >= 0.75
    assert r1["brier_score"] <= 0.20
    assert len(r1["calibration_bins"]) == 5
    assert len(r1["feature_weights"]) == 7

    # Monotonic distance & angle sanity: close central shot >> distant wide shot
    p_close_central = m1.predict_proba(
        shot_distance_m=8.0,
        open_goal_angle_rad=math.radians(48.0),
        blockers_in_cone=0,
        nearest_blocker_dist_m=4.0,
        goalkeeper_offset_m=1.5,
        carrier_pressure=0.1,
        is_inside_box=1.0,
    )
    p_distant_wide = m1.predict_proba(
        shot_distance_m=30.0,
        open_goal_angle_rad=math.radians(10.0),
        blockers_in_cone=3,
        nearest_blocker_dist_m=1.0,
        goalkeeper_offset_m=0.2,
        carrier_pressure=0.8,
        is_inside_box=0.0,
    )
    assert 0.0 <= p_close_central <= 1.0
    assert 0.0 <= p_distant_wide <= 1.0
    assert p_close_central > p_distant_wide * 3.0


def test_xg_model_validation_route_and_singleton():
    singleton = get_default_xg_model()
    assert singleton.get_compact_meta()["model_type"] == "calibrated_logistic_xg"

    report = get_xg_model_validation()
    assert report["model_type"] == "calibrated_logistic_xg"
    assert report["roc_auc"] >= 0.75
    assert report["brier_score"] <= 0.20
    assert "calibration_bins" in report and len(report["calibration_bins"]) == 5
    assert "feature_weights" in report and len(report["feature_weights"]) == 7
