import os

import pytest

from autotestlib.android.adb import (
    AdbNotFoundError,
    NoAndroidDeviceError,
    get_pose_drift_thresholds_from_preset,
)
from autotestlib.android.pose import calc_pose_max_deviation, collect_pose_samples_from_logcat
from autotestlib.perf_report import append_perf_hmd_pose_run


@pytest.mark.performance
@pytest.mark.slow
def test_performance_hmd_pose(case_log):
    """
    持续采集头显位姿，校验位姿偏移是否在合理范围内。
    """
    sample_seconds = int(os.environ.get("PERF_HMD_POSE_SAMPLE_SECONDS", "120"))
    preset_pos, preset_rot = get_pose_drift_thresholds_from_preset()
    pos_threshold_cm = float(
        os.environ.get("PERF_HMD_POSE_THRESHOLD_CM", str(preset_pos))
    )
    rot_threshold_deg = float(
        os.environ.get("PERF_HMD_POSE_THRESHOLD_DEG", str(preset_rot))
    )

    try:
        samples = collect_pose_samples_from_logcat(
            sample_seconds=sample_seconds,
            clear_before_sample=True,
        )
    except (AdbNotFoundError, NoAndroidDeviceError) as e:
        case_log(f"skip: {e}")
        pytest.skip(str(e))
    except RuntimeError as e:
        case_log(f"skip: {e}")
        pytest.skip(str(e))

    errors: list[str] = []
    logs: list[str] = [f"total_samples={len(samples)}"]

    max_pos_cm = max_rot_deg = None
    if len(samples) >= 2:
        max_pos_m, max_rot_deg = calc_pose_max_deviation(samples)
        max_pos_cm = max_pos_m * 100.0
        logs.append(f"delta={max_pos_cm:.3f}cm/{max_rot_deg:.3f}deg")
        if max_pos_cm > pos_threshold_cm:
            errors.append(
                f"position drift too large: {max_pos_cm:.3f}cm > {pos_threshold_cm:.3f}cm"
            )
        if max_rot_deg > rot_threshold_deg:
            errors.append(
                f"rotation drift too large: {max_rot_deg:.3f}deg > {rot_threshold_deg:.3f}deg"
            )
    else:
        errors.append("hmd pose samples < 2")

    passed = not errors
    summary = {
        "sample_seconds": sample_seconds,
        "total_samples": len(samples),
        "position_delta_cm": round(max_pos_cm, 6) if max_pos_cm is not None else None,
        "rotation_delta_deg": round(max_rot_deg, 6) if max_rot_deg is not None else None,
        "pos_threshold_cm": pos_threshold_cm,
        "rot_threshold_deg": rot_threshold_deg,
        "passed": passed,
    }
    report_path, report_sheet = append_perf_hmd_pose_run(summary)

    msg = f"{' | '.join(logs)} | report={report_path.name}, sheet={report_sheet}"
    case_log(msg)
    print(msg)

    assert not errors, "; ".join(errors)
