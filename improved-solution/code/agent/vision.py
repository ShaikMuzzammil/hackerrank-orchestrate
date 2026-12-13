"""Creative inspection with a vision model.

Still creatives are sent as they are. Videos are never uploaded whole: the
played window reported for the delivery is sampled into a few frames with
ffmpeg, and the vision model reads those frames in order. Every answer is
returned with the detail that supports it (timestamp, on-screen text, visual
element) so the agent can cite it.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile

from agent.llm import extract_json
from tools.metrics import ts

VIDEO_EXT = (".mp4", ".mov", ".webm", ".m4v")
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp", ".gif")

INSPECT_SYSTEM = (
    "You are a careful ad-operations creative reviewer. You only report what is visible in the supplied "
    "frames or image and in the supplied ad copy. Never guess. Answer with one JSON object only."
)


def is_video(path):
    return str(path).lower().endswith(VIDEO_EXT)


def played_window(segments):
    """Start and end (ms) of the footage that actually played, from the delivery's segment reports."""
    segs = sorted((s for s in segments if (s["playbacks_at_start"] or 0) > 0), key=lambda s: s["segment_start_ms"])
    if not segs:
        return None
    return segs[0]["segment_start_ms"], max(s["segment_end_ms"] for s in segs)


def frame_times(start_ms, end_ms, count=4):
    if end_ms <= start_ms:
        return [start_ms / 1000]
    step = (end_ms - start_ms) / 1000 / count
    return [round(start_ms / 1000 + step * (i + 0.5), 2) for i in range(count)]


def _ffmpeg_executable():
    """Find a system FFmpeg or the executable bundled with imageio-ffmpeg."""
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError):
        return None


def extract_frames(video, times, work_dir, width=640):
    """Decode one frame per timestamp; returns the list of JPEG paths (missing frames are skipped)."""
    exe = _ffmpeg_executable()
    if not exe:
        return []
    out_dir = tempfile.mkdtemp(prefix="frames_", dir=work_dir)
    paths = []
    for i, t in enumerate(times):
        target = os.path.join(out_dir, f"f{i:02d}.jpg")
        cmd = [exe, "-loglevel", "error", "-ss", str(t), "-i", video, "-frames:v", "1",
               "-vf", f"scale={width}:-2", "-q:v", "4", "-y", target]
        try:
            subprocess.run(cmd, capture_output=True, timeout=60, check=True)
        except (subprocess.SubprocessError, OSError):
            continue
        if os.path.exists(target) and os.path.getsize(target) > 0:
            paths.append(target)
    return paths


def inspect_creative(llm, media_path, question, window=None, work_dir=None, tag="vision", frames=4):
    """Ask one question about a creative. Returns dict(text, answer, frames, reference)."""
    work_dir = work_dir or llm.work_dir
    images, reference, frame_list = [], None, []
    if media_path and is_video(media_path):
        if window:
            start_ms, end_ms = window
        else:
            duration = _duration(media_path)
            start_ms, end_ms = 0, int(duration * 1000)
        times = frame_times(start_ms, end_ms, frames)
        frame_list = extract_frames(media_path, times, work_dir)
        images = frame_list
        reference = f"{ts(start_ms)}–{ts(end_ms)}"
        if not images:
            return {
                "text": None,
                "answer": {
                    "shots": [],
                    "compliant": None,
                    "evidence": "No video frames were decoded; visual compliance could not be checked.",
                    "reason": "Visual compliance remains unverified because no frames were available.",
                    "summary": "Video frames could not be extracted; the visual content was not reviewed.",
                    "notable_details": [],
                },
                "frames": [],
                "reference": reference,
            }
        where = (f"These {len(images)} frames are sampled in order from the video window {reference} "
                 f"(timestamps {', '.join(f'{t}s' for t in times)}).")
    elif media_path:
        images = [media_path]
        where = "The attached image is the full creative."
    else:
        where = "This ad has no attached image or video; it is copy only."
    prompt = f"{where}\n\n{question}"
    try:
        text = llm.chat(INSPECT_SYSTEM, prompt, tag=tag, images=images) if (images or not media_path) else None
    finally:
        if frame_list:
            shutil.rmtree(os.path.dirname(frame_list[0]), ignore_errors=True)
    answer = extract_json(text)
    return {"text": text, "answer": answer, "frames": [os.path.basename(f) for f in frame_list], "reference": reference}


def _duration(video):
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        try:
            import imageio_ffmpeg
            return float(imageio_ffmpeg.count_frames_and_secs(video)[1])
        except (ImportError, OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            return 0.0
    try:
        out = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration", "-of",
                              "default=noprint_wrappers=1:nokey=1", video], capture_output=True, text=True, timeout=60)
        return float(out.stdout.strip() or 0)
    except (ValueError, subprocess.SubprocessError, OSError):
        return 0.0


def compliance_question(requirement, ad_copy, cta):
    return (
        "Ad copy (as served): " + json.dumps(ad_copy or "") + "\n"
        "Call to action: " + json.dumps(cta or "") + "\n\n"
        "Signed placement requirement that the served creative must satisfy:\n" + requirement + "\n\n"
        "Decide whether the footage or image shown to the viewer in this placement, together with the copy and CTA, "
        "satisfies the requirement. Report only what you can see.\n"
        "Return JSON: {\"shots\": [{\"at\": \"timestamp of the frame\", \"scene\": \"what is shown\", "
        "\"on_screen_text\": [\"text visible in the frame\"]}], "
        "\"compliant\": true or false or null, \"evidence\": \"the exact visual detail, on-screen text or copy line that decides it\", "
        "\"reason\": \"one sentence\"}"
    )


def describe_question(focus=None):
    extra = f"\nPay particular attention to: {focus}." if focus else ""
    return (
        "Describe the creative in order. For each frame give the timestamp, the scene, who or what is shown, "
        "the product, and every piece of on-screen text." + extra + "\n"
        "Return JSON: {\"shots\": [{\"at\": \"timestamp\", \"scene\": \"...\", \"on_screen_text\": [\"...\"]}], "
        "\"summary\": \"two sentences\", \"notable_details\": [\"specific visual or copy details a marketer could reuse\"]}"
    )
