"""
cv_keypoints.py
Converts YOLO Pose output to the keypoint dictionary expected by analyzers.

We send a "right side" skeleton (COCO indices):
  6: right shoulder
  12: right hip
  14: right knee
  16: right ankle
"""

from typing import Dict, Optional, Tuple


def extract_right_side_keypoints(result) -> Optional[Dict[str, Tuple[float, float]]]:
    if result is None or getattr(result, "keypoints", None) is None:
        return None
    if len(result.keypoints) == 0:
        return None

    kps = result.keypoints[0].xy[0]  # shape (17,2)
    if kps is None or kps.shape[0] < 17:
        return None

    def pt(i: int):
        return (float(kps[i][0]), float(kps[i][1]))

    return {
        "shoulder": pt(6),
        "hip": pt(12),
        "knee": pt(14),
        "ankle": pt(16),
    }
