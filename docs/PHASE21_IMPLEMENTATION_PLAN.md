# PHASE 21 — VIDEO INTELLIGENCE INTEGRATION IMPLEMENTATION PLAN
## TacticalGhost | Video-to-Tracking-to-Tactical Intelligence Engine

---

## 1. Executive Summary & Purpose

The objective of **Phase 21** is to evolve TacticalGhost from a pre-recorded tracking analytics platform into a **video-driven football intelligence platform**. Coaches, performance analysts, and scouts will be able to upload raw match video (both full-pitch tactical-camera footage and broadcast feeds with camera cuts), automatically extract player and ball tracking information through a modular computer vision pipeline, project foot positions onto a standard FIFA pitch ($105\text{ m} \times 68\text{ m}$), and feed the resulting spatiotemporal telemetry directly into the existing TacticalGhost analytical engines (Phases 1–20) and automated reporting system.

Crucially, **provenance and epistemic honesty are preserved**:
- No synthetic or fabricated tracking data is ever generated.
- Detections, tracker predictions, interpolations, and calibrated coordinates are strictly distinguished via an explicit 7-tier epistemic evidence model.
- Broadcast footage with partial pitch views is explicitly labeled as `PARTIAL_PITCH_VIEW` rather than feigning complete pitch awareness.

---

## 2. Existing Platform Architecture

TacticalGhost currently operates on synchronized Metrica Sports tracking and event data (Games 1 and 2 at 25 Hz):

- **Data Ingestion (`app.core.dataloader`)**: Parses raw Cartesian coordinates, converts to metric $[0, 105] \times [0, 68]$ meters, and computes smoothed kinematics using Savitzky-Golay filters.
- **Pitch Geometry & Kinematics (`app.core.pitch`)**: Standard FIFA dimensions ($105\text{ m} \times 68\text{ m}$), coordinate transformations (normalized, metric, centered), velocity and acceleration vectors capped at physiological thresholds ($v_{\max} = 12.0\text{ m/s}, a_{\max} = 8.0\text{ m/s}^2$).
- **Pitch Control Engine (`app.core.pitch_control`)**: Vectorized Spearman (2018) continuous spatial arrival probability surface.
- **Tactical Modules (Phases 1–19)**:
  - *Space Creation*: Off-ball runs, marker dragging, vacated space.
  - *Defensive Vulnerability*: Defensive line height, compactness, contextual danger.
  - *Pressing*: Closing velocity vectors, time-to-contact, cover shadows.
  - *Player Interactions*: Passing viability, network synergy.
  - *Counterfactual Decisions*: Expected Threat ($xT$) advancement, Tactical Expected Value ($TEV$).
  - *Commercial Patterns & Opponent DNA*: Recurring overloads, pressing traps, transition profiles.
  - *Player Scouting*: 9 tactical archetypes, percentile radar plots.
  - *Coach Decision Support*: Formation compatibility, substitution simulation, tactical adjustments.
- **Automated Reporting (Phase 20)**: 7 structured report types generated as HTML, A4 PDF, and JSON dossiers.
- **Frontend SPA**: React 18, TypeScript 5.6, Vite, Tailwind CSS with Warm Cream (`#F5F0E6`) design system.

---

## 3. Video Intelligence Architecture

The video intelligence subsystem is organized as a decoupled, asynchronous computer vision and tracking pipeline in `backend/app/modules/video_intelligence/`:

```
[Raw Video: MP4 / MOV / WebM]
              │
              ▼
    1. INGESTION & VALIDATION
       - Codec, FPS, resolution, duration inspection
       - Job ID creation & status tracking
              │
              ▼
    2. PREPROCESSING & FRAME SAMPLING
       - Configurable sampling (native FPS, 5 Hz, 10 Hz)
       - Aspect-ratio preserving normalization
              │
              ▼
    3. COMPUTER VISION DETECTION (Parallel Streams)
       ├── Player / Referee / GK Detection (YOLO / OpenCV DNN)
       │   └── Foot-point ground contact estimation
       └── Ball Detection
           └── Motion-differencing & temporal candidate filtering
              │
              ▼
    4. MULTI-OBJECT TRACKING & TEAM CLASSIFICATION
       - Multi-object tracking (IoU + Kalman filtering)
       - Upper-torso HSV/RGB color clustering for team jersey identification
       - Track quality scoring (continuity, ID switches, fragmentation)
              │
              ▼
    5. CAMERA ANALYSIS & CALIBRATION
       ├── Tactical Camera Pipeline:
       │   - Line & keypoint detection
       │   - Planar homography matrix H estimation
       │   - Calibration quality (reprojection error)
       │   - Manual landmark correction hook
       └── Broadcast Camera Pipeline:
           - Shot boundary detection (camera cuts, replays)
           - Camera motion estimation (optical flow pan/tilt/zoom)
           - Shot classification (FULL_PITCH, PARTIAL_PITCH, CLOSE_UP)
           - Per-shot homography calibration
              │
              ▼
    6. COORDINATE TRANSFORMATION & QUALITY CONTROL
       - Pixel foot points → Pitch coordinates (x, y in meters)
       - Calibration uncertainty & out-of-bounds clipping
       - Evidence level tagging
              │
              ▼
    7. UNIFIED TRACKING EXPORT & ADAPTER LAYER
       - VideoTrackingDataset generation
       - Adapter to TacticalGhost TrackingFrame interface
              │
              ▼
    8. TACTICAL INTEGRATION & VIDEO-LINKED INSIGHTS
       - Execution of Phases 1–20 analytical engines
       - Video timestamp synchronization for interactive playback
```

---

## 4. Proposed Data Contracts & Schemas

### 4.1 Ingestion & Processing Job Schemas
- `VideoUploadResponse`: `job_id`, `filename`, `duration_s`, `fps`, `resolution`, `total_frames`, `status`.
- `VideoJobStatus`: `job_id`, `stage` (`UPLOADED`, `VALIDATING`, `PREPROCESSING`, `DETECTING`, `TRACKING`, `CALIBRATING`, `ANALYZING`, `COMPLETED`, `FAILED`), `progress_pct`, `processed_frames`, `total_frames`, `processing_fps`, `error_message`.
- `VideoProcessRequest`: `job_id`, `camera_type` (`tactical`, `broadcast`, `auto`), `sampling_fps` (e.g., 5.0, 10.0, 25.0), `home_team_color`, `away_team_color`, `enable_ball_tracking`.

### 4.2 Unified Video Tracking Record
Each recorded entity observation contains:
```python
class UnifiedTrackingRecord(BaseModel):
    match_id: str
    video_id: str
    frame_id: int
    timestamp: float
    track_id: str
    team_id: str                     # "Home", "Away", "Referee", "Unknown"
    object_type: str                 # "player", "goalkeeper", "referee", "ball"
    x_pixel: float
    y_pixel: float
    x_pitch: Optional[float]         # Metric coordinate [0, 105] or None if uncalibrated
    y_pitch: Optional[float]         # Metric coordinate [0, 68] or None if uncalibrated
    vx: float = 0.0
    vy: float = 0.0
    speed: float = 0.0
    acceleration: float = 0.0
    detection_confidence: float      # [0.0, 1.0]
    tracking_confidence: float       # [0.0, 1.0]
    calibration_confidence: float    # [0.0, 1.0]
    observation_type: str            # "OBSERVED_VIDEO_DETECTION", "PREDICTED_TRACKING_POSITION", etc.
    camera_shot_id: Optional[str]
    data_source: str = "video_derived"
```

### 4.3 Calibration & Shot Schemas
- `PitchCalibrationData`: `homography_matrix`, `reprojection_error_m`, `detected_landmarks`, `is_manual`, `calibration_quality`.
- `BroadcastShotSegment`: `shot_id`, `start_frame`, `end_frame`, `start_time_s`, `end_time_s`, `view_type` (`FULL_PITCH_VIEW`, `PARTIAL_PITCH_VIEW`, `CLOSE_UP`, `REPLAY`), `visible_player_count`, `pitch_coverage_pct`.

---

## 5. Technology & Model Evaluation

### 5.1 Object Detection
- **Primary Architecture**: OpenCV DNN with ONNX runtime (`cv2.dnn.readNetFromONNX`).
- **Pretrained Weights / Models**: Lightweight YOLOv8-ONNX (foot contact foot-point estimation via lower-bounding-box edge midpoint: $x_{\text{foot}} = x_{\min} + w/2, y_{\text{foot}} = y_{\max}$).
- **Fallbacks**: Color-based foreground blob segmentation & Haar cascade when running in zero-external-model offline environments.
- **Licensing & Execution**: Permissive MIT / Apache 2.0 runtime, CPU-first inference with optional CUDA backend.

### 5.2 Multi-Object Tracking
- **Algorithm**: ByteTrack / Kalman-IoU tracking:
  - High-confidence detection matching via Hungarian algorithm over IoU distances.
  - Low-confidence secondary matching for occluded or motion-blurred players.
  - Constant Velocity Model (Kalman Filter) for trajectory propagation.
  - Track lifecycle: `Tentative` (requires 3 consecutive detections) $\to$ `Confirmed` $\to$ `Lost` (coasting up to $N$ frames) $\to$ `Deleted`.

### 5.3 Team Jersey Classification
- **Approach**: Upper-torso crop analysis (top 20% to 60% of bounding box to eliminate shorts and socks).
- **Color Feature Space**: HSV hue-saturation histograms and RGB dominant color extraction via K-Means ($k=2$ or $k=3$ for referee/GK).
- **Temporal Voting**: Exponential moving average of cluster memberships to prevent flickering.

### 5.4 Ball Detection & Tracking
- **Challenge**: Small pixel signature ($3 \times 3$ to $10 \times 10$ pixels) and rapid displacement.
- **Approach**: Multi-frame temporal differencing within moving region of interest + circularity and brightness filtering.
- **Observation States**: Strict tagging as `DETECTED` vs. `PREDICTED` (Kalman coasting) vs. `MISSING`. Never fabricating possession from missing observations.

### 5.5 Pitch Calibration & Coordinate Homography
- **Mathematical Principle**: Planar perspective mapping between video pixel plane $(u, v)$ and pitch plane $(X, Y)$:
  $$\begin{bmatrix} X' \\ Y' \\ W' \end{bmatrix} = \mathbf{H} \begin{bmatrix} u \\ v \\ 1 \end{bmatrix}, \quad X = \frac{X'}{W'}, \quad Y = \frac{Y'}{W'}$$
- **Feature Landmarks**: Corner flags, penalty box corners, center circle, penalty arc, touchline intersections.
- **Direct Linear Transformation (DLT) & RANSAC**: Robust homography calculation with outlier rejection.
- **Manual Calibration Interface**: Allows user to drag 4 or more pitch reference points when automated line detection fails.

---

## 6. Hardware Requirements & Performance Constraints

| Tier | Configuration | Expected Processing Throughput |
| :--- | :--- | :--- |
| **Minimum Practical** | Intel Core i5 / AMD Ryzen 5 (4 cores), 8 GB RAM, Integrated Graphics | 5–8 FPS (using 5 Hz sampling, ~1:1 realtime for 10-second tactical clips) |
| **Recommended Development** | 6–8 CPU cores, 16 GB RAM, NVIDIA RTX GPU (CUDA) | 25–40 FPS (real-time processing of full 25 Hz footage) |
| **Storage Requirements** | ~50–200 MB per 1-minute video clip + ~10 MB tracking JSON cache |

**Graceful Degradation Design**:
- Configurable frame sampling: Process at 5 Hz or 10 Hz for rapid analysis, with spline interpolation for visualization.
- Asynchronous background workers: API requests return job tickets immediately; long-running video processing executes non-blockingly.

---

## 7. Testing Strategy

1. **Unit Testing (`backend/tests/test_video_*.py`)**:
   - `test_video_ingestion.py`: Upload validation, corrupt file rejection, metadata extraction.
   - `test_video_detection.py`: Bounding box geometry, foot-point coordinates, confidence ranges.
   - `test_video_tracking.py`: Track ID consistency, Kalman coasting, fragmentation handling.
   - `test_video_calibration.py`: Homography matrix inversion, pitch bounds checks, reprojection errors.
   - `test_video_broadcast.py`: Scene cut detection, shot classification, partial observation flags.
   - `test_video_integration.py`: Conversion of video tracking data into TacticalGhost `TrackingFrame` schema and execution of pitch control, space creation, and pressing engines.
2. **Regression Testing**:
   - All 120 existing backend tests must pass with 0 regressions.
   - Frontend TypeScript production build must succeed with 0 errors.

---

## 8. Implementation Stages (Execution Order)

- **STAGE 1**: Repository inspection and detailed architecture plan (`docs/PHASE21_IMPLEMENTATION_PLAN.md`). *(Current)*
- **STAGE 2**: Video upload, metadata extraction, validation, and job management subsystem.
- **STAGE 3**: Player, referee, and goalkeeper detection module with foot-point estimation.
- **STAGE 4**: Multi-object tracking and team jersey classification with uncertainty grading.
- **STAGE 5**: Dedicated ball detection, motion candidate filtering, and trajectory smoothing.
- **STAGE 6**: Tactical-camera pitch calibration, homography computation, and coordinate mapping.
- **STAGE 7**: Tactical-camera tracking export and analytical adapter integration (Phases 1–20).
- **STAGE 8**: Broadcast shot boundary detection and camera-aware tracking.
- **STAGE 9**: Cross-shot provisional identity management and per-shot calibration.
- **STAGE 10**: Video-linked tactical insight synchronization and timestamp navigation.
- **STAGE 11**: Frontend Video Intelligence Centre and comprehensive UI/UX navigation redesign.
- **STAGE 12**: Scientific validation methodology (`docs/PHASE21_VIDEO_VALIDATION_METHODOLOGY.md`), full test suite verification, and final documentation.
