"""Create a ChatGPT-assisted Instagram cover from a clip's transcript and frame."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import chatgpt, face_look, jobs
from .config import PROJECT_DIR

WIDTH, HEIGHT = 1080, 1920
BRAND_TEAL = (82, 167, 178)
BRAND_BLUE = (27, 91, 119)
WHITE = (248, 250, 250)
NAVY = (8, 28, 39)
POSTER_STYLE_ID = "reel-poster-generator-v4-centered-logo"
PANEL_NAVY = (0, 56, 75)
ACCENT_TEAL = (84, 210, 216)
TITLE_WHITE = (247, 247, 242)


def _progress(callback, percent, detail):
    if callback:
        callback(int(percent), detail)


def _read_transcript(srt_path, fallback=""):
    if not srt_path or not Path(srt_path).is_file():
        return str(fallback).strip()
    lines = []
    for line in Path(srt_path).read_text(encoding="utf-8-sig", errors="replace").splitlines():
        item = line.strip()
        if not item or item.isdigit() or "-->" in item:
            continue
        lines.append(item)
    return re.sub(r"\s+", " ", " ".join(lines)).strip() or str(fallback).strip()


def _openai_api_key():
    """Read the optional OpenAI credential from the process environment."""
    return os.environ.get("OPENAI_API_KEY", "").strip()


def _make_cover_brief(
    transcript,
    progress_cb=None,
    previous_headline="",
    generation_number=1,
    frame=None,
    focus=(0.5, 0.4),
):
    """Identify the clip's core SRT theme, then make a matching cover title."""
    # Send the complete clip transcript for theme accuracy. Clips are short; the
    # 6,000-character safety cap prevents unexpectedly large requests.
    compact = re.sub(r"\s+", " ", transcript).strip()
    if len(compact) > 6000:
        span = 1900
        starts = (0, max(0, (len(compact) - span) // 2), len(compact) - span)
        title_context = " … ".join(compact[start : start + span].strip() for start in starts)
    else:
        title_context = compact
    prompt = (
        "You create an accurate Instagram cover title from one short clip's SRT. Read the "
        "entire supplied transcript first. Determine the single main subject/message and state "
        "it as a concrete 3–8 word theme. Then write a clear 2–4 word headline of at most "
        "22 characters including spaces, that represents that theme for a viewer who has not "
        "seen the clip. It "
        "must read as a complete, meaningful phrase on its own. Do not copy a random phrase from "
        "the beginning or ending. Do not use fragments, filler, or words that do not form a "
        "meaningful title. Stay in the transcript's dominant language. Do not add facts, slogans, "
        "religious rulings, or scripture that are not explicitly supported. Return theme and "
        "headline only in the required JSON fields. "
        + ("Avoid repeating: " + previous_headline + ". " if previous_headline else "")
        + "\nCLIP SRT TRANSCRIPT:\n"
        + title_context
    )
    schema = {
        "type": "object",
        "properties": {"theme": {"type": "string"}, "headline": {"type": "string"}},
        "required": ["theme", "headline"],
        "additionalProperties": False,
    }
    _progress(progress_cb, 12, "ChatGPT is choosing a cover title")
    # A ceiling, not a charge: a title takes about 30 tokens, but a model that
    # reasons first needs room for it.
    result = chatgpt.request("covers", prompt, schema, "clip_cover_brief", 800, timeout=90)
    theme = str(result.get("theme", "")).strip()
    headline = str(result.get("headline", "")).strip()
    headline = re.sub(r"\s+", " ", headline).strip().strip("`*_\"“”' .,:;!?–—-•#")
    theme = re.sub(r"\s+", " ", theme).strip().strip("`*_\"“”' .,:;!?–—-•#")
    mood = "reflective"
    if (
        not headline
        or len(headline) > 90
        or not 2 <= len(headline.split()) <= 4
        or not 2 <= len(theme.split()) <= 8
    ):
        raise chatgpt.ChatGPTError(
            "ChatGPT did not return a usable title. Make the cover again, or type your own title."
        )
    return headline, mood, jobs.model("covers"), theme


def _agreed_face(found):
    """The box most detectors agree on, or ``None`` (2.9.78).

    ``found``: ``(detector, x, y, width, height)``. One detector alone often
    takes a sleeve or a cushion for a face; two seldom make the same mistake.
    """

    def overlap(a, b):
        across = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
        down = min(a[2] + a[4], b[2] + b[4]) - max(a[2], b[2])
        if across <= 0 or down <= 0:
            return 0.0
        shared = across * down
        return shared / (a[3] * a[4] + b[3] * b[4] - shared)

    best = None
    for box in found:
        group = [other for other in found if overlap(box, other) >= 0.45]
        rank = (len({other[0] for other in group}), box[3])
        if rank[0] >= 2 and (best is None or rank > best[0]):
            best = (rank, group)
    if best is None:
        return None
    middle = [sorted(box[side] for box in best[1]) for side in (1, 2, 3, 4)]
    return tuple(int(values[len(values) // 2]) for values in middle)


def _tilted_face_boxes(gray):
    """What eleven more detectors see: ``(detector, x, y, width, height)``."""
    import cv2
    import numpy as np

    height, width = gray.shape
    even = cv2.createCLAHE(2.0, (8, 8)).apply(gray)
    folder = Path(cv2.data.haarcascades)
    settings = {"scaleFactor": 1.08, "minNeighbors": 4, "minSize": (35, 35)}
    found = []
    for name in ("default", "alt", "alt2"):
        cascade = cv2.CascadeClassifier(str(folder / f"haarcascade_frontalface_{name}.xml"))
        for angle in (0, -15, 15):
            turn = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1)
            turned = (
                cv2.warpAffine(even, turn, (width, height), borderMode=cv2.BORDER_REPLICATE)
                if angle
                else even
            )
            undo = cv2.invertAffineTransform(turn)
            for x, y, w, h in cascade.detectMultiScale(turned, **settings):
                center = undo @ np.array([x + w / 2, y + h / 2, 1.0])
                found.append((f"{name}{angle}", center[0] - w / 2, center[1] - h / 2, w, h))
    cascade = cv2.CascadeClassifier(str(folder / "haarcascade_profileface.xml"))
    for x, y, w, h in cascade.detectMultiScale(even, **settings):
        found.append(("left", x, y, w, h))
    for x, y, w, h in cascade.detectMultiScale(cv2.flip(even, 1), **settings):
        found.append(("right", width - x - w, y, w, h))
    return found


def _find_tilted_face(gray):
    """Find a face the usual detector misses: looking down, tilted or sideways."""
    return _agreed_face(_tilted_face_boxes(gray))


def _face_and_sharpness(image):
    """Rank clear, attentive-looking frames with a face and visible eye detail."""
    import cv2
    import numpy as np

    analysis_image = image.copy()
    analysis_image.thumbnail((960, 960), Image.Resampling.LANCZOS)
    rgb = np.asarray(analysis_image.convert("RGB"))
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    focus = (0.5, 0.38)
    face_bonus = 0.0
    details = {
        "face": False,
        "eyes_visible": 0,
        "gesture_hint": False,
        "face_top": None,
        "face_bottom": None,
        "face_center_y": None,
    }
    try:
        cascade = cv2.CascadeClassifier(
            str(Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml")
        )
        faces = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=4, minSize=(35, 35))
        eyes = cv2.CascadeClassifier(
            str(Path(cv2.data.haarcascades) / "haarcascade_eye_tree_eyeglasses.xml")
        )

        def count_eyes(x, y, w, h):
            face_gray = gray[
                max(0, y) : min(gray.shape[0], y + h), max(0, x) : min(gray.shape[1], x + w)
            ]
            upper_face = face_gray[: max(1, int(face_gray.shape[0] * 0.62)), :]
            found_eyes = (
                eyes.detectMultiScale(upper_face, scaleFactor=1.08, minNeighbors=5, minSize=(8, 8))
                if not eyes.empty()
                else ()
            )
            # Keep only detections in separated left/right halves to ignore
            # duplicate detections of glasses frames.
            eye_centers = sorted(
                (int(ex + ew / 2), int(ey + eh / 2)) for ex, ey, ew, eh in found_eyes
            )
            separated = []
            for center in eye_centers:
                if not separated or all(
                    abs(center[0] - prior[0]) > w * 0.16 for prior in separated
                ):
                    separated.append(center)
            return min(2, len(separated))

        # A box without eyes may be a sleeve or a cushion, and a speaker who
        # looks down is often missed: then several detectors have to agree.
        box = max(faces, key=lambda rect: rect[2] * rect[3]) if len(faces) else None
        eyes_visible = count_eyes(*box) if box is not None else 0
        # The usual detector is sure: such a moment goes before the others.
        details["clear_view"] = eyes_visible > 0
        if not eyes_visible:
            box = _find_tilted_face(gray)
            eyes_visible = count_eyes(*box) if box is not None else 0
        if box is not None:
            x, y, w, h = box
            focus = ((x + w / 2) / analysis_image.width, (y + h / 2) / analysis_image.height)
            face_bonus = min(500.0, (w * h / (analysis_image.width * analysis_image.height)) * 8000)
            details["face"] = True
            details["face_top"] = y / analysis_image.height
            details["face_bottom"] = (y + h) / analysis_image.height
            details["face_center_y"] = (y + h / 2) / analysis_image.height
            # Favor a face sitting higher in the frame, leaving room for the
            # bottom logo/title group while sharpness and visible eyes remain key.
            face_bonus += max(0, min(180, (0.58 - details["face_center_y"]) * 600))

            # Two visible eyes is a useful, inexpensive proxy for a camera-facing,
            # alert portrait. Avoids frames where the speaker is turned away or
            # their eyes are likely closed; it is a ranking signal, not emotion AI.
            details["eyes_visible"] = eyes_visible
            if eyes_visible >= 2:
                face_bonus += 85
            elif eyes_visible == 1:
                face_bonus += 12
            else:
                face_bonus -= 100

            # A hand-like skin region near the torso is only a gentle preference;
            # the face itself is excluded so it cannot count as a gesture.
            hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
            skin = cv2.inRange(hsv, (0, 18, 45), (25, 190, 255))
            torso_y = min(skin.shape[0], y + h + int(h * 0.12))
            torso = skin[torso_y:, :]
            if torso.size:
                contours, _ = cv2.findContours(torso, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                min_hand_area = max(120, int(analysis_image.width * analysis_image.height * 0.0015))
                max_hand_area = int(analysis_image.width * analysis_image.height * 0.12)
                details["gesture_hint"] = any(
                    min_hand_area <= cv2.contourArea(contour) <= max_hand_area
                    for contour in contours
                )
                if details["gesture_hint"]:
                    face_bonus += 25
    except Exception:
        pass
    exposure_penalty = abs(float(np.mean(gray)) - 126) * 0.45
    return sharpness + face_bonus - exposure_penalty, focus, details["face"], details


def _speaker_portrait_crop(image, speaker_center_x=0.5):
    """Match the speaker-centered 9:16 crop used to render the saved clip."""
    image = image.convert("RGB")
    width, height = image.size
    crop_width = min(width, max(2, int(height * 9 / 16 / 2) * 2))
    if crop_width >= width:
        return image
    try:
        center_x = min(0.95, max(0.05, float(speaker_center_x))) * width
    except (TypeError, ValueError):
        center_x = width / 2
    left = int(min(max(0, center_x - crop_width / 2), width - crop_width))
    left -= left % 2
    return image.crop((left, 0, left + crop_width, height))


def _crop_around_face(image, speaker_center_x, focus):
    """The 9:16 crop with the detected face in the middle (2.9.79).

    ``focus`` is the face's place in the crop around the speaker's usual
    position. Returns the new crop and the face's place in it: 0.5 across,
    except when the video ends too close to the face; then the zoom in
    ``_compose`` brings it to the middle.
    """
    usual = _speaker_portrait_crop(image, speaker_center_x)
    width, crop_width = image.width, usual.width
    if crop_width >= width:
        return usual, focus

    def left_edge(center):
        left = int(min(max(0, center * width - crop_width / 2), width - crop_width))
        return left - left % 2

    usual_center = min(0.95, max(0.05, float(speaker_center_x)))
    face_x = left_edge(usual_center) + focus[0] * crop_width
    left = left_edge(face_x / width)
    crop = image.convert("RGB").crop((left, 0, left + crop_width, image.height))
    return crop, ((face_x - left) / crop_width, focus[1])


def rank_speaker_frames(candidates, anchor=None):
    """Return every frame that may be used for the cover, best first.

    Each candidate is ``(score, path, focus, has_face, details, timestamp)``.
    Only moments where the speaker looks good are options (2.11.7,
    ``face_look``), however many there are. Without any, moments where they are
    only turned away or looking down; without those, the single best one, so
    there is always a cover.

    When no face could be judged: the one-second anchor frame (the moment the
    clip poster was taken) first if it shows a face, unless only the backup
    detectors saw it there (2.9.78); then frames with visible eyes, then other
    face frames, each by score; without a face, the anchor and the sharpest.
    """
    judged = [c for c in candidates if c[4].get("look_score") is not None]
    if judged:

        def best_first(options):
            # The zoom needs the face box; a hand before the face hides it.
            options = [c for c in options if c[3]] or options
            return sorted(options, key=lambda c: c[4]["look_score"], reverse=True)

        for fine in (("",), face_look.POSE_PROBLEMS):
            options = [c for c in judged if c[4]["look_problem"] in fine]
            if options:
                return best_first(options)
        return [max(judged, key=lambda c: c[4]["look_score"])]
    speaker = [c for c in candidates if c[3]]
    if speaker:

        def clear(candidate):
            return bool(candidate[4].get("clear_view"))

        leads = (
            anchor is not None and anchor[3] and (clear(anchor) or not any(map(clear, speaker)))
        )
        ranked = [anchor] if leads else []
        ranked += sorted(
            (c for c in speaker if c not in ranked),
            key=lambda c: (clear(c), bool(c[4].get("eyes_visible", 0)), c[0]),
            reverse=True,
        )
    else:
        ranked = [anchor] if anchor is not None else []
        ranked += sorted(
            (c for c in candidates if c is not anchor), key=lambda c: c[0], reverse=True
        )
    return ranked


def choose_speaker_frame(options, previous_timestamp=None):
    """Pick the option after the one the current cover uses (wrapping around).

    With no previous cover, or one whose frame is not among the options, the
    first (best) option is used.
    """
    if previous_timestamp is not None and len(options) > 1:
        for index, option in enumerate(options):
            if abs(float(option[5]) - float(previous_timestamp)) <= 0.3:
                return options[(index + 1) % len(options)], (index + 1) % len(options)
    return options[0], 0


def _look(picture):
    """The speaker's look in a picture, or None. A cover never fails over it."""
    try:
        return face_look.read(picture)
    except Exception as exc:
        print(f"[cover] The speaker's expression could not be checked: {exc}")
        return None


def _face_centered(opened, speaker_center_x):
    """The 9:16 crop around the speaker, where its middle is, and their look.

    A speaker who leans out of the usual crop is cut off there, so it moves
    to the face first.
    """
    crop = _speaker_portrait_crop(opened, speaker_center_x)
    look = _look(crop)
    if look is None or crop.width >= opened.width:
        return crop, speaker_center_x, look
    left = min(max(0, speaker_center_x * opened.width - crop.width / 2), opened.width - crop.width)
    center = (left + look["center"][0] * crop.width) / opened.width
    crop = _speaker_portrait_crop(opened, center)
    return crop, center, _look(crop) or look


def _frame_times(start, end):
    """The moments to look at: the clip poster's, then evenly through the clip."""
    duration = max(0.2, float(end) - float(start))
    count = max(12, min(40, int(duration / 1.5)))
    anchor = float(start) + min(1.0, duration / 2)
    times = [float(start) + duration * (index + 0.5) / count for index in range(count)]
    return [anchor] + [time for time in times if abs(time - anchor) > 0.2]


def _save_frame(source, timestamp, target):
    from imageio_ffmpeg import get_ffmpeg_exe

    command = [
        get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-ss", f"{timestamp:.3f}",
        "-i", str(source), "-frames:v", "1", "-y", str(target),
    ]  # fmt: skip
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return result.returncode == 0 and target.is_file()
    except (OSError, subprocess.SubprocessError):
        return False


def _extract_best_frame(
    video_path, start, end, progress_cb=None, previous_timestamp=None, speaker_center_x=0.5
):
    source = Path(video_path)
    if not source.is_file():
        raise RuntimeError("The original project video could not be found for cover creation.")
    try:
        speaker_center_x = min(0.95, max(0.05, float(speaker_center_x)))
    except (TypeError, ValueError):
        speaker_center_x = 0.5
    timestamps = _frame_times(start, end)
    looks = []  # (path, middle of the crop, look, timestamp), in time order
    with tempfile.TemporaryDirectory(prefix="mwn-cover-") as temporary:
        paths = [Path(temporary) / f"frame-{index}.png" for index in range(len(timestamps))]
        with ThreadPoolExecutor(max_workers=3) as pool:
            saved = pool.map(lambda job: _save_frame(source, *job), zip(timestamps, paths))
            for index, (ok, path, timestamp) in enumerate(zip(saved, paths, timestamps), 1):
                if ok:
                    with Image.open(path) as opened:
                        _crop, center, look = _face_centered(opened, speaker_center_x)
                    looks.append((path, center, look, timestamp))
                _progress(
                    progress_cb,
                    30 + int(20 * index / len(timestamps)),
                    f"Finding a good moment of the speaker ({index}/{len(timestamps)})",
                )
        if not looks:
            raise RuntimeError("Could not extract a usable frame from the original video.")
        # The slower face check for the zoom only where the speaker looks good.
        good = [item for item in looks if item[2] and not face_look.problem(item[2])]
        looks = good or looks
        scores = iter(face_look.compare([item[2] for item in looks if item[2]]))
        candidates, anchor_candidate = [], None
        for path, center, look, timestamp in looks:
            with Image.open(path) as opened:
                candidate_frame = _speaker_portrait_crop(opened, center)
                score, focus, has_face, details = _face_and_sharpness(candidate_frame)
            details["center_x"] = center
            if look:
                details["look_problem"] = face_look.problem(look)
                details["look_score"] = round(next(scores), 3)
            candidate = (score, path, focus, has_face, details, timestamp)
            if timestamp == timestamps[0]:
                anchor_candidate = candidate
            candidates.append(candidate)
        # A new cover uses the best option; making it again moves to the next one.
        options = rank_speaker_frames(candidates, anchor_candidate)
        chosen, rank = choose_speaker_frame(options, previous_timestamp)
        # Read the winner before TemporaryDirectory removes the extracted frames.
        center = chosen[4]["center_x"]
        with Image.open(chosen[1]) as opened:
            if chosen[3]:
                chosen_frame, focus = _crop_around_face(opened, center, chosen[2])
            else:
                chosen_frame, focus = _speaker_portrait_crop(opened, center), chosen[2]
    details = dict(chosen[4])
    details["frame_rank"] = rank + 1
    details["frame_options"] = [round(float(option[5]), 3) for option in options]
    return chosen_frame, focus, chosen[3], details, chosen[5]


def _cover_crop_geometry(image_size, size, focus):
    width, height = size
    image_width, image_height = image_size
    scale = max(width / image_width, height / image_height)
    resized_width = round(image_width * scale)
    resized_height = round(image_height * scale)
    fx = min(1.0, max(0.0, float(focus[0]))) * resized_width
    fy = min(1.0, max(0.0, float(focus[1]))) * resized_height
    left = int(min(max(0, fx - width / 2), resized_width - width))
    top = int(min(max(0, fy - height / 2), resized_height - height))
    return resized_width, resized_height, left, top


def _cover_crop(image, size, focus=(0.5, 0.4)):
    image = image.convert("RGB")
    width, height = size
    resized_width, resized_height, left, top = _cover_crop_geometry(image.size, size, focus)
    resized = image.resize((resized_width, resized_height), Image.Resampling.LANCZOS)
    return resized.crop((left, top, left + width, top + height))


def _font(size, bold=True):
    fonts = Path("C:/Windows/Fonts")
    options = (
        [fonts / "arialbd.ttf", fonts / "segoeuib.ttf"]
        if bold
        else [fonts / "arial.ttf", fonts / "segoeui.ttf"]
    )
    for path in options:
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size=size)
            except OSError:
                pass
    return ImageFont.load_default()


def _logo(path):
    if not path or not Path(path).is_file():
        return None
    image = Image.open(path).convert("RGBA")
    pixels = image.load()
    for y in range(image.height):
        for x in range(image.width):
            r, g, b, a = pixels[x, y]
            # Keep the supplied logo's navy and teal exactly as designed; remove
            # only its white canvas so it sits cleanly over the video frame.
            if min(r, g, b) > 230 and max(r, g, b) - min(r, g, b) < 22:
                pixels[x, y] = (r, g, b, 0)
    # The supplied PNG has a large square white canvas. Center the visible mark,
    # not that original canvas, or transparent padding makes the logo look off.
    alpha = image.getchannel("A").point(lambda value: 255 if value > 8 else 0)
    bounds = alpha.getbbox()
    if not bounds:
        return image
    image = image.crop(bounds)
    padded = Image.new("RGBA", (image.width + 2, image.height + 2), (0, 0, 0, 0))
    padded.alpha_composite(image, (1, 1))
    return padded


def _display_text(text):
    """Shape Arabic for Pillow while leaving other scripts unchanged."""
    if not re.search(r"[\u0600-\u06ff\ufb50-\ufdff\ufe70-\ufeff]", text):
        return text
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display

        return get_display(arabic_reshaper.reshape(text))
    except ImportError:
        return text


def _wrap(draw, text, font, max_width):
    """Wrap words using the final shaped text width, including for Arabic."""
    lines, current = [], ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        measured = _display_text(candidate)
        if current and draw.textbbox((0, 0), measured, font=font)[2] > max_width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def _face_y_after_crop(image_size, size, focus, face_details, key):
    """Map an already-detected source face edge (0–1) into the 9:16 crop (0–1)."""
    value = face_details.get(key)
    if value is None:
        return None
    _, resized_height, _, crop_top = _cover_crop_geometry(image_size, size, focus)
    return (float(value) * resized_height - crop_top) / size[1]


def _face_bottom_after_crop(image_size, size, focus, face_details):
    """Map the already-detected source face bottom into the 9:16 crop."""
    return _face_y_after_crop(image_size, size, focus, face_details, "face_bottom")


# The chin should sit no further than this fraction of the cover height above
# the logo badge; a larger gap zooms the speaker photo in to close it.
MAX_CHIN_TO_BADGE_GAP = 0.10


def _reframe_zoom(chin_y, badge_top_y, height=HEIGHT, max_gap=None):
    """Return the top-anchored zoom (>= 1) that brings the chin near the badge.

    Zooming with the top edge fixed moves a point at ``y`` to ``y * zoom``, so
    the chin reaches ``badge_top - max_gap * height`` at ``target / chin``.
    There is deliberately no zoom cap: the user requires the face to always
    reach the badge; ``_restore_detail`` sharpens if the zoom softens it.
    """
    if chin_y is None or badge_top_y is None or chin_y <= 0:
        return 1.0
    if max_gap is None:
        max_gap = MAX_CHIN_TO_BADGE_GAP
    target = float(badge_top_y) - height * max_gap
    if target <= chin_y:
        return 1.0
    return target / float(chin_y)


def _centering_zoom(center_x, width=WIDTH):
    """Zoom (>= 1) at which a view with ``center_x`` in its middle stays inside the photo."""
    side = min(center_x, width - center_x)
    return 1.0 if side <= 0 else max(1.0, width / 2 / side)


def _laplacian_sharpness(image, box=None):
    import cv2
    import numpy as np

    region = image.crop(box) if box else image
    gray = cv2.cvtColor(np.asarray(region.convert("RGB")), cv2.COLOR_RGB2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def _restore_detail(zoomed, reference, face_box=None):
    """Sharpen a zoomed photo only if it lost detail against the unzoomed one.

    Compares Laplacian sharpness of the face area (whole image without a face)
    and raises an unsharp mask step by step until at least 90% of the original
    sharpness is back, with a ceiling that keeps skin and beards natural.
    """
    from PIL import ImageFilter

    target = _laplacian_sharpness(reference[0], reference[1]) * 0.90
    current = _laplacian_sharpness(zoomed, face_box)
    if current >= target:
        return zoomed, 0
    best, used = zoomed, 0
    for percent in (40, 70, 100, 130):
        candidate = zoomed.filter(ImageFilter.UnsharpMask(radius=1.6, percent=percent, threshold=3))
        best, used = candidate, percent
        if _laplacian_sharpness(candidate, face_box) >= target:
            break
    return best, used


def _zoom_speaker(speaker_frame, focus, zoom, center_x, view_top=0.0):
    """Re-crop the source frame ``zoom`` times tighter, from ``view_top`` down.

    Works from the original frame (one resample), centered on the face
    horizontally, so the result is as sharp as the source allows.
    """
    if zoom <= 1.0:
        return _cover_crop(speaker_frame, (WIDTH, HEIGHT), focus)
    image = speaker_frame.convert("RGB")
    resized_width, resized_height, left, top = _cover_crop_geometry(
        image.size, (WIDTH, HEIGHT), focus
    )
    scale = resized_width / image.width
    view_w, view_h = WIDTH / zoom, HEIGHT / zoom
    x0 = min(max(0.0, center_x - view_w / 2), WIDTH - view_w)
    box = (
        (left + x0) / scale,
        (top + view_top) / scale,
        (left + x0 + view_w) / scale,
        (top + view_top + view_h) / scale,
    )
    return image.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS, box=box)


# Fixed logo lockup: the same logo size and badge position on every cover.
LOGO_SIZE = 150
LOGO_BADGE_TOP = 1340
# Titles are at most two lines in one fixed font size on every cover. At 108 px
# a line of about 15 characters fits, so a 2–4 word, 22-character title fits.
TITLE_MAX_LINES = 2
TITLE_FONT_SIZE = 108
TITLE_LINE_GAP = 9
MAX_PANEL_WIDTH = WIDTH - 132


def _fit_title(headline, draw, available_height):
    """Pick the most balanced 1–2 line split at the fixed title font size.

    Returns ``(lines, display_lines, fonts, boxes, panel_heights, total_height)``
    or ``None`` when the title cannot fit two lines at that size (the font is
    never shrunk, so every cover's text is the same size).
    """
    words = headline.strip().split()
    if not words:
        return None
    splits = [[" ".join(words)]] if len(words) == 1 else []
    # Two lines at most (TITLE_MAX_LINES), split at any word boundary.
    splits += [[" ".join(words[:cut]), " ".join(words[cut:])] for cut in range(1, len(words))]
    max_text_width = MAX_PANEL_WIDTH - 72
    font = _font(TITLE_FONT_SIZE)
    # One reference height for every line, so panels and baselines match on
    # every cover whatever letters (descenders, capitals) a line contains.
    ref = draw.textbbox((0, 0), "ÁAgy", font=font)
    panel_height = ref[3] - ref[1] + 34
    best = None
    for lines in splits:
        display_lines = [_display_text(line) for line in lines]
        boxes = []
        for line in display_lines:
            box = draw.textbbox((0, 0), line, font=font)
            boxes.append((box[0], ref[1], box[2], ref[3]))
        widths = [box[2] - box[0] for box in boxes]
        if max(widths) > max_text_width:
            continue
        panel_heights = [panel_height] * len(lines)
        total_height = sum(panel_heights) + TITLE_LINE_GAP * (len(lines) - 1)
        if total_height > available_height:
            continue
        # Most balanced: the smallest widest line.
        if best is None or max(widths) < best[0]:
            fonts = [font] * len(lines)
            best = (
                max(widths),
                (lines, display_lines, fonts, boxes, panel_heights, total_height),
            )
    return best[1] if best else None


def _compose(speaker_frame, focus, headline, mood, logo, face_quality, reframe_info=None):
    """Keep the still natural and place a logo/title lockup below the speaker's face."""
    canvas = _cover_crop(speaker_frame, (WIDTH, HEIGHT), focus).convert("RGBA")
    # Eyes are not required (2.9.78): a face without them was confirmed by
    # several detectors, and the zoom rule holds when the speaker looks down.
    reliable_face = bool(face_quality.get("face"))
    face_bottom = (
        _face_bottom_after_crop(speaker_frame.size, (WIDTH, HEIGHT), focus, face_quality)
        if reliable_face
        else None
    )
    detected_face_bottom = face_bottom
    face_top = (
        _face_y_after_crop(speaker_frame.size, (WIDTH, HEIGHT), focus, face_quality, "face_top")
        if reliable_face
        else None
    )
    if face_bottom is None:
        # The frame is already cropped using the clip's speaker center. Haar
        # detection can miss profiles or glasses, so keep the title in the
        # lower area instead of dropping the speaker or aborting the cover.
        face_bottom = 0.54
    # Keep every graphic below the detected face or conservative fallback area.
    safe_top = int(float(face_bottom) * HEIGHT) + 76
    group_bottom = HEIGHT - 48

    # A restrained logo-palette gradient darkens only the lower photo area. Its
    # upper edge starts after the face, leaving skin tones and the room natural.
    # (Drawn after the title layout is fixed, so a reframed photo sits under it.)
    gradient_top = min(HEIGHT - 1, max(safe_top - 18, int(HEIGHT * 0.48)))

    # Keep the source logo colors intact and give the navy mark a soft pale-blue
    # medallion for contrast against the dark gradient (never a white tile).
    # The logo is always the same size and its badge always sits at the same
    # place (LOGO_BADGE_TOP), so every cover lines up in the profile grid.
    logo = logo.copy() if logo else None
    if logo:
        logo.thumbnail((LOGO_SIZE, LOGO_SIZE), Image.Resampling.LANCZOS)
    logo_gap = 17 if logo else 0
    group_top = LOGO_BADGE_TOP
    if safe_top > group_top:
        raise RuntimeError(
            "The presenter’s face sits too low for the cover logo and title. "
            "Make the cover again to try another moment."
        )
    title_top_limit = group_top + (LOGO_SIZE + 24 + logo_gap if logo else 0)

    panel_draw = ImageDraw.Draw(canvas, "RGBA")
    chosen = _fit_title(headline, panel_draw, group_bottom - title_top_limit)
    if chosen is None:
        raise RuntimeError(
            "The cover title is too long for two lines at the fixed title size. "
            "Make the cover again for a shorter one, or type your own."
        )
    lines, display_lines, fonts, boxes, panel_heights, total_height = chosen

    # Close a large chin-to-badge gap by zooming the photo in, top edge fixed
    # (never touching the text). The title layout above is already fixed, so
    # its text and badge stay identical, and no empty area ever opens up.
    chin_y = detected_face_bottom * HEIGHT if detected_face_bottom is not None else None
    zoom = _reframe_zoom(chin_y, group_top)
    resized_width, _, crop_left, _ = _cover_crop_geometry(
        speaker_frame.size, (WIDTH, HEIGHT), focus
    )
    center_x = float(focus[0]) * resized_width - crop_left
    view_top = 0.0
    if chin_y is not None:
        # The face is always in the middle (2.9.79). Where the video ends too
        # close to it, zoom in until it is, with the chin kept at the same
        # height: then the top is trimmed instead of the chin moving down.
        chin_goal = chin_y * zoom
        zoom = max(zoom, _centering_zoom(center_x))
        view_top = max(0.0, chin_y - chin_goal / zoom)
    x0 = min(max(0.0, center_x - WIDTH / zoom / 2), WIDTH - WIDTH / zoom)
    info = {
        "face_detected": chin_y is not None,
        "chin_y": None if chin_y is None else round(chin_y),
        "badge_top_y": group_top,
        "gap_before_px": None if chin_y is None else round(group_top - chin_y),
        "zoom": round(zoom, 3),
        "gap_after_px": None if chin_y is None else round(group_top - (chin_y - view_top) * zoom),
        "face_center_x": None if chin_y is None else round((center_x - x0) * zoom),
        "sharpen_percent": 0,
    }
    if chin_y is None:
        print("[cover] No reliable face detected; skipped the chin-to-badge zoom.")
    elif zoom > 1.0:
        reference = canvas.convert("RGB")
        zoomed = _zoom_speaker(speaker_frame, focus, zoom, center_x, view_top)
        # Face area before and after the zoom, for the sharpness comparison.
        top_y = face_top * HEIGHT if face_top is not None else chin_y * 0.6
        half = max(40.0, (chin_y - top_y) / 2)
        ref_box = (
            int(max(0, center_x - half)),
            int(max(0, top_y)),
            int(min(WIDTH, center_x + half)),
            int(chin_y),
        )
        zoom_box = (
            int(max(0, (ref_box[0] - x0) * zoom)),
            int(max(0, (ref_box[1] - view_top) * zoom)),
            int(min(WIDTH, (ref_box[2] - x0) * zoom)),
            int(min(HEIGHT, (ref_box[3] - view_top) * zoom)),
        )
        zoomed, info["sharpen_percent"] = _restore_detail(zoomed, (reference, ref_box), zoom_box)
        canvas = zoomed.convert("RGBA")
        panel_draw = ImageDraw.Draw(canvas, "RGBA")
    if reframe_info is not None:
        reframe_info.update(info)

    # A restrained logo-palette gradient darkens only the lower photo area.
    gradient_height = max(1, HEIGHT - gradient_top)
    gradient = Image.new("RGBA", (1, gradient_height), (0, 0, 0, 0))
    gradient_pixels = gradient.load()
    for y in range(gradient_height):
        t = y / max(1, gradient_height - 1)
        eased = t * t * (3 - 2 * t)
        alpha = round(238 * eased)
        # Blend from logo blue into deep blue-navy at the bottom.
        color = tuple(round(BRAND_BLUE[i] * (1 - eased) + PANEL_NAVY[i] * eased) for i in range(3))
        gradient_pixels[0, y] = (*color, alpha)
    canvas.alpha_composite(
        gradient.resize((WIDTH, gradient_height), Image.Resampling.BILINEAR), (0, gradient_top)
    )

    if logo:
        badge_w = logo.width + 34
        badge_h = logo.height + 24
        badge_top = group_top
        badge_left = (WIDTH - badge_w) // 2
        badge_center_x = badge_left + badge_w / 2
        logo_x = round(badge_center_x - logo.width / 2)
        badge_draw = ImageDraw.Draw(canvas, "RGBA")
        badge_draw.rounded_rectangle(
            (badge_left, badge_top, badge_left + badge_w, badge_top + badge_h),
            radius=26,
            fill=(188, 229, 235, 235),
        )
        canvas.alpha_composite(logo, (logo_x, badge_top + (badge_h - logo.height) // 2))
        title_top = badge_top + badge_h + logo_gap
    else:
        title_top = group_top
    top = title_top
    panel_bounds = []
    for index, (line, visual_line, font, bbox, panel_height) in enumerate(
        zip(lines, display_lines, fonts, boxes, panel_heights)
    ):
        text_width = bbox[2] - bbox[0]
        panel_width = min(MAX_PANEL_WIDTH, text_width + 64)
        # Short, consistent stagger recreates the energetic stacked-panel silhouette.
        offsets = (-16, 0, 14)
        center_x = WIDTH // 2 + offsets[min(index, 2)]
        left = int(center_x - panel_width / 2)
        right = left + panel_width
        bottom = top + panel_height
        panel_draw.rounded_rectangle((left, top, right, bottom), radius=30, fill=(*PANEL_NAVY, 255))
        text_y = top + (panel_height - (bbox[3] - bbox[1])) / 2 - bbox[1]
        color = TITLE_WHITE if index < len(lines) - 1 or len(lines) == 1 else ACCENT_TEAL
        panel_draw.text(
            (center_x - text_width / 2 - bbox[0], text_y),
            visual_line,
            font=font,
            fill=(*color, 255),
        )
        panel_bounds.append((left, top, right, bottom))
        top = bottom + TITLE_LINE_GAP

    # Reference-style teal motion marks stay outside the title backing and face.
    if panel_bounds:
        first = panel_bounds[0]
        last = panel_bounds[-1]
        mark_color = (*ACCENT_TEAL, 255)
        for x1, y1, x2, y2 in (
            (38, first[1] + 18, 92, first[1] + 42),
            (54, first[1] + 68, 100, first[1] + 68),
            (WIDTH - 92, last[3] - 54, WIDTH - 40, last[3] - 38),
            (WIDTH - 100, last[3] - 14, WIDTH - 56, last[3] - 14),
        ):
            clear_of_panels = all(
                y2 < bounds[1] - 6
                or y1 > bounds[3] + 6
                or x2 < bounds[0] - 10
                or x1 > bounds[2] + 10
                for bounds in panel_bounds
            )
            if clear_of_panels:
                panel_draw.line((x1, y1, x2, y2), fill=mark_color, width=14)
    return canvas.convert("RGB")


def _extract_frame_at_timestamp(video_path, timestamp, progress_cb=None, speaker_center_x=0.5):
    """Re-extract the saved cover frame for caption-only regeneration."""
    from imageio_ffmpeg import get_ffmpeg_exe

    with tempfile.TemporaryDirectory(prefix="mwn-cover-caption-") as temporary:
        frame_path = Path(temporary) / "frame.png"
        command = [
            get_ffmpeg_exe(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            f"{max(0.0, float(timestamp)):.3f}",
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            "-y",
            str(frame_path),
        ]
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode or not frame_path.is_file():
            raise RuntimeError("Could not reload the current cover frame from the source video.")
        with Image.open(frame_path) as opened:
            frame, speaker_center_x, _look_there = _face_centered(opened, speaker_center_x)
            _, focus, face_found, details = _face_and_sharpness(frame)
            if face_found:
                frame, focus = _crop_around_face(opened, speaker_center_x, focus)
    _progress(progress_cb, 52, "Keeping the current cover image")
    return frame, focus, face_found, details, float(timestamp)


def generate_reel_cover(
    clip,
    project_dir=None,
    logo_path=None,
    progress_cb=None,
    regenerate_caption_only=False,
    custom_text="",
):
    """Create or regenerate a high-quality 1080x1920 cover from the clip.

    ``custom_text``: when it has any text, that exact text is the cover title
    and ChatGPT is not called at all. Only when it is empty does ChatGPT read
    the clip's SRT and write its own title.
    """
    custom_text = re.sub(r"\s+", " ", str(custom_text or "")).strip()
    source = clip.get("source_video")
    if not source and project_dir:
        source = next((str(p) for p in Path(project_dir).glob("source.*") if p.is_file()), None)
    if not source:
        raise RuntimeError(
            "This project does not have its original video available for cover creation."
        )
    start = float(clip.get("start", 0) or 0)
    end = float(clip.get("end", start + float(clip.get("duration", 45) or 45)) or start + 45)
    transcript = _read_transcript(clip.get("srt"), clip.get("post_text") or clip.get("title", ""))
    if not custom_text and len(transcript.strip()) < 12:
        raise RuntimeError("There is not enough transcript text to create a relevant cover.")
    if not custom_text and not _openai_api_key():
        raise RuntimeError(
            "ChatGPT is not connected, so it can't write a cover title. Connect it under Setup, "
            "or type your own title."
        )
    project = (
        Path(project_dir) if project_dir else Path(clip.get("project_dir") or Path(source).parent)
    )
    clip_name = re.sub(r"[^\w.-]+", "_", Path(clip.get("path", "Instagram Reel")).stem).strip("._")
    output_dir = project / "covers" / (clip_name or "clip")
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / "instagram-cover.png"
    metadata_path = output_dir / "cover.json"
    previous = {}
    try:
        previous = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        pass
    try:
        generation_number = max(0, int(previous.get("generation_number", 0))) + 1
    except (TypeError, ValueError):
        generation_number = 1

    def make_title():
        if custom_text:
            # The user's own words go on the cover exactly as typed: no
            # ChatGPT call, no rewording.
            _progress(progress_cb, 12, "Using your custom cover text")
            return custom_text, "reflective", "custom text (no ChatGPT)", ""
        return _make_cover_brief(
            transcript, progress_cb, previous.get("headline", ""), generation_number
        )

    _progress(progress_cb, 3, "Reading this clip's transcript")
    if regenerate_caption_only and previous.get("source_frame_seconds") is not None:
        frame, focus, face_found, frame_quality, timestamp = _extract_frame_at_timestamp(
            source,
            previous["source_frame_seconds"],
            progress_cb,
            speaker_center_x=clip.get("speaker_center_x", 0.5),
        )
        headline, mood, headline_model, clip_theme = make_title()
    else:
        frame, focus, face_found, frame_quality, timestamp = _extract_best_frame(
            source,
            start,
            end,
            progress_cb,
            previous_timestamp=previous.get("source_frame_seconds"),
            speaker_center_x=clip.get("speaker_center_x", 0.5),
        )
        headline, mood, headline_model, clip_theme = make_title()
    _progress(progress_cb, 68, "Drawing the cover")
    selected_logo = _logo(logo_path or PROJECT_DIR / "logo.png")
    if selected_logo is None:
        raise RuntimeError(
            "The masjid logo is missing. Restore logo.png beside the app, then make the cover again."
        )
    reframe_info = {}
    try:
        image = _compose(frame, focus, headline, mood, selected_logo, frame_quality, reframe_info)
    except RuntimeError as exc:
        if custom_text and "too long" in str(exc):
            raise RuntimeError(
                "Your custom cover text is too long to fit on two lines at the fixed "
                "title size. Shorten it and try again."
            ) from exc
        raise
    # Replace atomically so repeated regenerations always refresh the existing
    # cover file cleanly, even while the gallery still displays the prior image.
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix="instagram-cover-", suffix=".png", dir=output_dir, delete=False
        ) as temporary:
            temp_path = Path(temporary.name)
        image.save(temp_path, format="PNG", optimize=True)
        os.replace(temp_path, output_path)
    finally:
        if temp_path and temp_path.exists():
            temp_path.unlink(missing_ok=True)
    metadata = {
        "provider": "SRT theme analysis + transcript-based title + local reel-poster-generator renderer",
        "style_id": POSTER_STYLE_ID,
        "style_version": 4,
        "openai_text_model": jobs.model("covers"),
        "openai_image_model": None,
        "generation_number": generation_number,
        "headline": headline,
        # The user's own cover text, or "" when ChatGPT wrote the title.
        "custom_text": custom_text,
        "clip_theme": clip_theme,
        "design_mood": mood,
        "headline_model": headline_model,
        "source_video": str(source),
        "source_frame_seconds": round(timestamp, 3),
        "speaker_face_detected": face_found,
        "speaker_eyes_visible_estimate": frame_quality.get("eyes_visible", 0),
        "speaker_gesture_hint": frame_quality.get("gesture_hint", False),
        "frame_selection_note": (
            "Speaker-centered portrait crop. Only moments where the speaker looks good are "
            "options (an estimate made on this PC). A new cover uses the best one; each "
            "regenerate moves to the next."
        ),
        # Why no moment was good enough, or "" when this one is.
        "speaker_look_problem": frame_quality.get("look_problem", ""),
        # 1-based position of this frame among the options, and the
        # timestamps (seconds in the source video) of those options.
        # A title-only regenerate keeps the frame, so it keeps these too.
        "speaker_frame_rank": frame_quality.get("frame_rank", previous.get("speaker_frame_rank")),
        "speaker_frame_options": frame_quality.get(
            "frame_options", previous.get("speaker_frame_options")
        ),
        "speaker_frame_preserved": True,
        # Chin-to-logo-badge check: zoom > 1 means the photo was zoomed in (top
        # edge fixed) to bring the chin toward the badge; skipped with no face.
        "chin_badge_reframe": reframe_info,
        "resolution": [WIDTH, HEIGHT],
        "cover_path": str(output_path),
    }
    metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    _progress(progress_cb, 100, "Instagram cover is ready")
    return {**metadata, "output_dir": str(output_dir)}
