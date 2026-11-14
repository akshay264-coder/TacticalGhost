"""
Generates synthetic football test clips for Phase 21 validation:
1. tactical_sample_match.mp4 (Elevated tactical camera wide pitch view)
2. broadcast_sample_match.mp4 (Broadcast footage with scene cut and partial views)
"""

from pathlib import Path
import cv2
import numpy as np

VIDEOS_DIR = Path("backend/data/videos")
VIDEOS_DIR.mkdir(parents=True, exist_ok=True)


def generate_tactical_sample():
    path = VIDEOS_DIR / "tactical_sample_match.mp4"
    w, h, fps = 1280, 720, 25.0
    duration_s = 4.0
    n_frames = int(fps * duration_s)

    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    out = cv2.VideoWriter(str(path), fourcc, fps, (w, h))

    for f in range(n_frames):
        # Green grass field
        frame = np.full((h, w, 3), (35, 125, 45), dtype=np.uint8)
        # Pitch lines
        cv2.rectangle(frame, (80, 80), (w - 80, h - 80), (255, 255, 255), 2)
        cv2.line(frame, (w // 2, 80), (w // 2, h - 80), (255, 255, 255), 2)
        cv2.circle(frame, (w // 2, h // 2), 70, (255, 255, 255), 2)

        # 6 Home players (Red: BGR 25, 25, 220)
        for i in range(6):
            px = int(250 + i * 110 + np.sin(f * 0.1 + i) * 15)
            py = int(180 + (i % 3) * 160 + np.cos(f * 0.1) * 10)
            cv2.rectangle(frame, (px, py), (px + 24, py + 55), (25, 25, 220), -1)

        # 6 Away players (Blue: BGR 220, 25, 25)
        for i in range(6):
            px = int(450 + i * 90 - np.sin(f * 0.08 + i) * 12)
            py = int(200 + (i % 3) * 150 - np.cos(f * 0.08) * 8)
            cv2.rectangle(frame, (px, py), (px + 24, py + 55), (220, 25, 25), -1)

        # Moving ball (White)
        bx = int(350 + f * 12)
        by = int(320 + np.sin(f * 0.2) * 25)
        cv2.circle(frame, (bx, by), 6, (255, 255, 255), -1)

        out.write(frame)

    out.release()
    print(f"Generated {path} ({path.stat().st_size} bytes)")


def generate_broadcast_sample():
    path = VIDEOS_DIR / "broadcast_sample_match.mp4"
    w, h, fps = 1280, 720, 25.0
    n_frames = 100

    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    out = cv2.VideoWriter(str(path), fourcc, fps, (w, h))

    # Shot 1: Wide pitch view (frames 0 to 59)
    for f in range(60):
        frame = np.full((h, w, 3), (40, 130, 50), dtype=np.uint8)
        cv2.rectangle(frame, (100, 100), (w - 100, h - 100), (255, 255, 255), 2)
        # 4 Home players, 4 Away players
        for i in range(4):
            cv2.rectangle(frame, (300 + i * 120, 220), (324 + i * 120, 275), (20, 20, 220), -1)
            cv2.rectangle(frame, (400 + i * 110, 250), (424 + i * 110, 305), (220, 20, 20), -1)
        out.write(frame)

    # Shot 2: Camera Cut to Close-up player shot (frames 60 to 99)
    for f in range(40):
        # Dark stadium tunnel / dugout background
        frame = np.full((h, w, 3), (25, 25, 30), dtype=np.uint8)
        # Single large player close-up
        cv2.rectangle(frame, (500, 150), (780, 650), (30, 30, 230), -1)
        out.write(frame)

    out.release()
    print(f"Generated {path} ({path.stat().st_size} bytes)")


if __name__ == "__main__":
    generate_tactical_sample()
    generate_broadcast_sample()
