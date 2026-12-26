"""Does the speaker look good in a picture? Runs on this PC, no AI service (2.11.7).

Two small OpenCV models in ``assets/faces``: YuNet finds the face with its
eyes, nose and mouth, and a MobileFaceNet reads the expression. Pictures stay
on this PC.
"""

from __future__ import annotations

import threading
from functools import lru_cache
from pathlib import Path
from typing import Any

FOLDER = Path(__file__).with_name("assets") / "faces"
EXPRESSIONS = ("angry", "disgust", "fearful", "happy", "neutral", "sad", "surprised")
# Where the eyes, nose and mouth corners go in the 112 px picture the
# expression model was trained on.
PLACES = ((38.29, 51.70), (73.53, 51.50), (56.03, 71.74), (41.55, 92.37), (70.73, 92.20))
_lock = threading.Lock()  # the models are shared and not thread-safe

# Set from 144 moments of 12 real clips.
MIN_PLEASANT = 0.70  # happy and neutral together
MAX_SURPRISED = 0.08  # a wide-open mouth in mid-word
MAX_TURNED = 0.40  # the nose this far from between the eyes: a side view
MAX_DOWN = 0.70  # the nose this far down from eyes to mouth: looking down
MIN_SURE = 0.86  # half hidden, blurred or bent-over faces score lower
MIN_SCORE = 0.2  # a little of everything above, such as eyes down and half turned
# Not ideal, but never an unflattering expression: used when nothing better is there.
POSE_PROBLEMS = ("turned away", "looking down", "face unclear", "not their best")


def _eye_shade(picture, left, right) -> float:
    """How light the eyes are against the cheek: open eyes show dark pupils.

    Only comparable within one clip, where the light and the glasses are the same.
    """
    import cv2
    import numpy as np

    turn, _ = cv2.estimateAffinePartial2D(
        np.array([left, right], np.float32), np.array([[100, 120], [220, 120]], np.float32)
    )
    if turn is None:
        return 1.0
    gray = cv2.cvtColor(cv2.warpAffine(picture, turn, (320, 200)), cv2.COLOR_BGR2GRAY)
    shades = [
        np.percentile(gray[108:134, x - 16 : x + 16], 8)
        / max(1.0, np.percentile(gray[150:175, x - 20 : x + 20], 50))
        for x in (100, 220)
    ]
    return float(np.mean(shades))


@lru_cache(maxsize=1)
def _models():
    import cv2
    import numpy as np

    # Read as bytes: OpenCV can't open a path with non-English letters.
    def load(name):
        return np.frombuffer((FOLDER / name).read_bytes(), np.uint8)

    finder = cv2.FaceDetectorYN.create(
        "onnx", load("face_detection_yunet_2023mar.onnx"), np.empty(0, np.uint8), (320, 320), 0.6
    )
    reader = cv2.dnn.readNetFromONNX(
        load("facial_expression_recognition_mobilefacenet_2022july.onnx")
    )
    return finder, reader


def find(picture):
    """Every face in a BGR picture: x, y, width, height, eyes, nose, mouth, sureness."""
    with _lock:
        finder, _reader = _models()
        finder.setInputSize((picture.shape[1], picture.shape[0]))
        faces = finder.detect(picture)[1]
    return [] if faces is None else list(faces)


def read(image) -> dict[str, Any] | None:
    """Measure the biggest face in a PIL picture, or None without a face."""
    import cv2
    import numpy as np

    picture = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2BGR)
    height, width = picture.shape[:2]
    scale = min(1.0, 640 / max(height, width))
    small = cv2.resize(picture, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    with _lock:
        finder, reader = _models()
        finder.setInputSize((small.shape[1], small.shape[0]))
        faces = finder.detect(small)[1]
        if faces is None:
            return None
        face = max(faces, key=lambda row: row[2] * row[3])
        x, y, w, h = (float(value) / scale for value in face[:4])
        points = (face[4:14] / scale).reshape(5, 2).astype(np.float32)
        turn, _ = cv2.estimateAffinePartial2D(
            points, np.array(PLACES, np.float32), method=cv2.LMEDS
        )
        if turn is None:
            return None
        aligned = cv2.warpAffine(picture, turn, (112, 112))
        rgb = cv2.cvtColor(aligned, cv2.COLOR_BGR2RGB).astype(np.float32)
        reader.setInput(cv2.dnn.blobFromImage((rgb / 255 - 0.5) / 0.5))
        output = reader.forward().ravel()
    chances = np.exp(output - output.max())
    chances /= chances.sum()
    # Measured along the face's own axes, so a tilted head is not "turned".
    left, right, nose = points[0], points[1], points[2]
    eyes, mouth = (left + right) / 2, (points[3] + points[4]) / 2
    across = (right - left) / max(1.0, float(np.linalg.norm(right - left)))
    down = np.array([-across[1], across[0]])
    face_height = max(1.0, float((mouth - eyes) @ down))
    return {
        "expression": {name: float(c) for name, c in zip(EXPRESSIONS, chances, strict=True)},
        "turned": abs(float((nose - eyes) @ across)) / max(1.0, float(np.linalg.norm(right - left))),
        "down": float((nose - eyes) @ down) / face_height,
        "sure": float(face[14]),
        "whole": x > 0 and x + w < width and y > 0 and y + h < height,
        "sharp": float(cv2.Laplacian(cv2.cvtColor(aligned, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var()),
        "eye_shade": _eye_shade(picture, left, right),
        "center": ((x + w / 2) / width, (y + h / 2) / height),
    }


def problem(look: dict[str, Any] | None) -> str:
    """Why this picture is not fit for a cover, or "" when it is."""
    if look is None:
        return "no clear face"
    mood = look["expression"]
    if not look["whole"]:
        return "face cut off"
    # The expression goes first: it is what must never be on a cover.
    if mood["surprised"] > MAX_SURPRISED:
        return "surprised"
    if mood["happy"] + mood["neutral"] < MIN_PLEASANT:
        return max(("angry", "disgust", "fearful", "sad"), key=mood.get)
    if look["turned"] > MAX_TURNED:
        return "turned away"
    if look["down"] > MAX_DOWN:
        return "looking down"
    if look["sure"] < MIN_SURE:
        return "face unclear"
    return "" if score(look) >= MIN_SCORE else "not their best"


def score(look: dict[str, Any] | None) -> float:
    """How good the speaker looks, higher is better. A smile beats a plain look."""
    if look is None:
        return -9.0
    mood = look["expression"]
    return (
        0.8 * mood["happy"]
        + 0.6 * mood["neutral"]
        - (mood["angry"] + mood["disgust"] + mood["fearful"] + mood["sad"] + mood["surprised"])
        - 0.8 * look["turned"]
        - 2.0 * max(0.0, look["down"] - 0.5)
        - (0.0 if look["whole"] else 1.0)
        + min(0.2, look["sharp"] / 5000)
    )


def compare(looks: list[dict[str, Any]]) -> list[float]:
    """The scores of one clip's moments, better where the eyes are more open."""
    shades = sorted(look["eye_shade"] for look in looks)
    usual = shades[len(shades) // 2] if shades else 0.0
    return [
        score(look) + 3.0 * max(-0.2, min(0.2, usual - look["eye_shade"])) for look in looks
    ]
