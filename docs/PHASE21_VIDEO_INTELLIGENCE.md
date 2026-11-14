# PHASE 21 — VIDEO INTELLIGENCE INTEGRATION
## TacticalGhost | Video-to-Tracking-to-Tactical Intelligence Platform

---

## 1. Overview & Capabilities

**Phase 21** transforms TacticalGhost into an end-to-end **video-driven football intelligence platform**. Users can upload match recordings (tactical camera wide shots or broadcast television feeds), extract spatiotemporal player and ball tracking coordinates, map foot-points onto standard FIFA pitch dimensions ($105\text{ m} \times 68\text{ m}$), and run the complete TacticalGhost analytical suite (pitch control, space creation, pressing dynamics, and decision evaluation).

### Key Architectural Tenets:
1. **Zero Data Fabrication**: Observations, Kalman predictions, and interpolations are strictly differentiated.
2. **Camera-Aware Calibration**: Tactical cameras utilize planar Direct Linear Transformation (DLT) homography; broadcast footage uses shot boundary detection and per-shot recalibration.
3. **Seamless Analytics Reuse**: Video-derived tracking feeds directly into existing Phases 1–20 engines via `VideoTrackingAdapter`.
4. **Video-Linked Insights**: Tactical moments link to authentic video timestamps for immediate visual verification.

---

## 2. Video Processing Pipeline Workflow

```
[Raw Match Video: MP4, MOV, WebM]
                │
                ▼
      1. INGESTION & VALIDATION
         - Codec, FPS, resolution, duration inspection
         - Format verification & decodability check
                │
                ▼
      2. PREPROCESSING & SAMPLING
         - Configurable target frame sampling (5, 10, or 25 Hz)
         - Frame aspect-ratio preservation
                │
                ▼
      3. COMPUTER VISION DETECTION
         ├── Player / Referee / Goalkeeper Detection
         │   └── Ground-contact foot-point calculation
         └── Ball Localization
             └── Temporal differencing & circularity filtering
                │
                ▼
      4. MULTI-OBJECT TRACKING & TEAM CLASSIFICATION
         - IoU + spatial proximity association with Hungarian matching
         - Upper-torso HSV/RGB color clustering for team jersey identification
         - Track continuity & quality metrics
                │
                ▼
      5. CAMERA ANALYSIS & CALIBRATION
         ├── Tactical Camera Pipeline:
         │   - Planar homography matrix H estimation
         │   - Reprojection error minimization
         │   - Manual landmark correction interface
         └── Broadcast Camera Pipeline:
             - Shot boundary cut detection via color histogram differencing
             - Shot classification (FULL_PITCH, PARTIAL_PITCH, CLOSE_UP)
             - Per-shot calibration & pitch coverage calculation
                │
                ▼
      6. COORDINATE TRANSFORMATION & QUALITY CONTROL
         - Perspective projection: (u, v) [pixels] -> (X, Y) [meters]
         - Out-of-bounds safety clamping
         - 7-tier evidence level tagging
                │
                ▼
      7. UNIFIED TRACKING EXPORT & ADAPTER LAYER
         - UnifiedTrackingRecord generation
         - Adapter to TacticalGhost TrackingFrame interface
                │
                ▼
      8. TACTICAL INTEGRATION & VIDEO-LINKED INSIGHTS
         - Execution of pitch control, pressing, and space creation models
         - Temporal synchronization of tactical insights to video timestamps
```

---

## 3. Computer Vision & Mathematical Models

### 3.1 Foot-Point Ground-Contact Estimation
For any detected bounding box $(x_{\min}, y_{\min}, x_{\max}, y_{\max})$, the player's ground contact location (where boots touch the grass) is:
$$\vec{p}_{\text{foot}} = \left(\frac{x_{\min} + x_{\max}}{2}, y_{\max}\right)$$
Using bounding box centers $(x_c, y_c)$ introduces significant perspective distortion, projecting players several meters away from their true pitch position.

### 3.2 Planar Homography Projection
Planar perspective mapping between video pixels $(u, v)$ and pitch plane $(X, Y)$ in meters:
$$\begin{bmatrix} X' \\ Y' \\ W' \end{bmatrix} = \mathbf{H} \begin{bmatrix} u \\ v \\ 1 \end{bmatrix}, \quad X = \frac{X'}{W'}, \quad Y = \frac{Y'}{W'}$$
where $\mathbf{H} \in \mathbb{R}^{3 \times 3}$ is computed via Direct Linear Transformation (DLT) with RANSAC outlier filtering.

### 3.3 Multi-Object Tracking & Kalman State Estimation
Entity state vector $\vec{x} = [x, y, v_x, v_y]^T$ updated at frame interval $\Delta t$:
$$\vec{x}_{k} = \mathbf{F}\vec{x}_{k-1} + \mathbf{w}_k, \quad \vec{z}_k = \mathbf{H}_{\text{meas}}\vec{x}_k + \mathbf{v}_k$$
Coasted predictions during momentary occlusions are flagged as `PREDICTED_TRACKING_POSITION` with decay confidence.

---

## 4. API Reference

All endpoints are hosted under `/api/video-intelligence/`:

| Endpoint | Method | Description |
| :--- | :---: | :--- |
| `/upload` | POST | Upload MP4/MOV/WebM video with format and integrity checks |
| `/jobs` | GET | List all registered video intelligence jobs |
| `/jobs/{id}` | GET | Retrieve full metadata and processing state for a job |
| `/jobs/{id}/status` | GET | Lightweight polling endpoint for stage and percentage progress |
| `/jobs/{id}/process` | POST | Launch asynchronous computer vision tracking pipeline |
| `/jobs/{id}/calibrate` | POST | Submit manual point correspondences for homography calibration |
| `/jobs/{id}/shots` | GET | List broadcast shot cuts and pitch coverage metrics |
| `/jobs/{id}/tracks` | GET | Retrieve tracking frames or unified tracking records |
| `/jobs/{id}/quality` | GET | Retrieve track continuity, missing ratio, and ID switches |
| `/jobs/{id}/analytics` | GET | Retrieve video-linked tactical insights with timestamps |
| `/jobs/{id}/export` | GET | Download validated tracking dataset as JSON |
| `/jobs/{id}` | DELETE | Remove video file, job record, and tracking artifacts |

---

## 5. Hardware Specifications & Performance

| Hardware Tier | Configuration | Processing Throughput |
| :--- | :--- | :---: |
| **Minimum Practical** | Intel Core i5 / Ryzen 5 (4 cores), 8 GB RAM | 6–10 FPS at 10 Hz sampling |
| **Recommended Development** | Intel Core i7 / Ryzen 7, 16 GB RAM, NVIDIA RTX GPU | 25–40 FPS at native frame rate |

---

## 6. Known Limitations

- **Optical Occlusion**: Crowded penalty box situations cause temporary bounding box merges.
- **Broadcast Out-of-Frame Players**: Broadcast feeds display 8–14 players at any instant; TacticalGhost discloses partial pitch coverage and never fabricates unobserved player coordinates.
- **Ball Signature**: In wide tactical footage, the ball occupies few pixels; trajectory smoothing is applied, and unobserved intervals are labeled as `MISSING`.
