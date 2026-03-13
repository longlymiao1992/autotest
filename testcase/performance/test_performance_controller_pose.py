import os

import pytest

from autotestlib.android.adb import (
    AdbNotFoundError,
    NoAndroidDeviceError,
    get_pose_drift_thresholds_from_preset,
)
from autotestlib.android.controller_tracking import (
    calc_controller_max_deviation,
    collect_controller_pose_samples_from_logcat,
)
from autotestlib.perf_report import append_perf_controller_pose_run


@pytest.mark.performance
@pytest.mark.slow
def test_performance_controller_pose(case_log):
    """
    持续采集手柄位姿，校验左右手柄位姿偏移是否在合理范围内。
    """
    sample_seconds = int(os.environ.get("PERF_CONTROLLER_POSE_SAMPLE_SECONDS", "120"))
    preset_pos, preset_rot = get_pose_drift_thresholds_from_preset()
    pos_threshold_cm = float(
        os.environ.get("PERF_CONTROLLER_POSE_THRESHOLD_CM", str(preset_pos))
    )
    rot_threshold_deg = float(
        os.environ.get("PERF_CONTROLLER_POSE_THRESHOLD_DEG", str(preset_rot))
    )

    try:
        samples = collect_controller_pose_samples_from_logcat(
            sample_seconds=sample_seconds,
            clear_before_sample=True,
        )
    except (AdbNotFoundError, NoAndroidDeviceError) as e:
        case_log(f"skip: {e}")
        pytest.skip(str(e))

    left_samples = [s for s in samples if s.mask == 0]
    right_samples = [s for s in samples if s.mask == 1]

    errors: list[str] = []
    logs: list[str] = [f"total_samples={len(samples)}, left={len(left_samples)}, right={len(right_samples)}"]

    left_pos_cm = left_rot_deg = right_pos_cm = right_rot_deg = None
    if len(left_samples) >= 2:
        left_pos_m, left_rot_deg = calc_controller_max_deviation(left_samples)
        left_pos_cm = left_pos_m * 100.0
        logs.append(f"left_delta={left_pos_cm:.3f}cm/{left_rot_deg:.3f}deg")
        if left_pos_cm > pos_threshold_cm:
            errors.append(
                f"left position drift too large: {left_pos_cm:.3f}cm > {pos_threshold_cm:.3f}cm"
            )
        if left_rot_deg > rot_threshold_deg:
            errors.append(
                f"left rotation drift too large: {left_rot_deg:.3f}deg > {rot_threshold_deg:.3f}deg"
            )
    else:
        errors.append("left controller samples < 2")

    if len(right_samples) >= 2:
        right_pos_m, right_rot_deg = calc_controller_max_deviation(right_samples)
        right_pos_cm = right_pos_m * 100.0
        logs.append(f"right_delta={right_pos_cm:.3f}cm/{right_rot_deg:.3f}deg")
        if right_pos_cm > pos_threshold_cm:
            errors.append(
                f"right position drift too large: {right_pos_cm:.3f}cm > {pos_threshold_cm:.3f}cm"
            )
        if right_rot_deg > rot_threshold_deg:
            errors.append(
                f"right rotation drift too large: {right_rot_deg:.3f}deg > {rot_threshold_deg:.3f}deg"
            )
    else:
        errors.append("right controller samples < 2")

    passed = not errors
    summary = {
        "sample_seconds": sample_seconds,
        "total_samples": len(samples),
        "left_samples": len(left_samples),
        "right_samples": len(right_samples),
        "left_position_delta_cm": round(left_pos_cm, 6) if left_pos_cm is not None else None,
        "left_rotation_delta_deg": round(left_rot_deg, 6) if left_rot_deg is not None else None,
        "right_position_delta_cm": round(right_pos_cm, 6) if right_pos_cm is not None else None,
        "right_rotation_delta_deg": round(right_rot_deg, 6) if right_rot_deg is not None else None,
        "pos_threshold_cm": pos_threshold_cm,
        "rot_threshold_deg": rot_threshold_deg,
        "passed": passed,
    }
    report_path, report_sheet = append_perf_controller_pose_run(summary)

    msg = f"{' | '.join(logs)} | report={report_path.name}, sheet={report_sheet}"
    case_log(msg)
    print(msg)

    assert not errors, "; ".join(errors)
