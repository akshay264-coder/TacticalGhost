"""
2D Kalman Filter for Spatiotemporal Player State Estimation.
State vector: [x, y, vx, vy]^T.
Measurement vector: [x, y]^T.
"""

from typing import Tuple
import numpy as np


class KalmanPlayerTracker:
    """
    Constant-velocity Kalman filter for single-player foot-point tracking.
    Smooths jitter and coasts across momentary detection drops/occlusions.
    """

    def __init__(self, init_x: float, init_y: float, dt: float = 0.1):
        self.dt = dt
        # State vector: [x, y, vx, vy]^T
        self.x = np.array([init_x, init_y, 0.0, 0.0], dtype=np.float64)

        # State transition matrix F
        self.F = np.array([
            [1.0, 0.0, dt,  0.0],
            [0.0, 1.0, 0.0, dt ],
            [0.0, 0.0, 1.0, 0.0],
            [0.0, 0.0, 0.0, 1.0]
        ], dtype=np.float64)

        # Measurement matrix H
        self.H = np.array([
            [1.0, 0.0, 0.0, 0.0],
            [0.0, 1.0, 0.0, 0.0]
        ], dtype=np.float64)

        # State covariance P
        self.P = np.eye(4, dtype=np.float64) * 10.0

        # Process noise covariance Q
        q_pos = 1.0
        q_vel = 4.0
        self.Q = np.array([
            [0.25 * dt**4 * q_pos, 0.0,                  0.5 * dt**3 * q_pos,  0.0                ],
            [0.0,                  0.25 * dt**4 * q_pos, 0.0,                  0.5 * dt**3 * q_pos],
            [0.5 * dt**3 * q_pos,  0.0,                  dt**2 * q_vel,        0.0                ],
            [0.0,                  0.5 * dt**3 * q_pos,  0.0,                  dt**2 * q_vel      ]
        ], dtype=np.float64)

        # Measurement noise covariance R (optical detection noise)
        self.R = np.eye(2, dtype=np.float64) * 4.0

    def predict(self) -> Tuple[float, float]:
        """Projects state and covariance ahead by dt."""
        self.x = self.F @ self.x
        self.P = self.F @ self.P @ self.F.T + self.Q
        return float(self.x[0]), float(self.x[1])

    def update(self, meas_x: float, meas_y: float):
        """Incorporates new visual observation."""
        z = np.array([meas_x, meas_y], dtype=np.float64)
        y = z - (self.H @ self.x)  # Measurement residual
        S = self.H @ self.P @ self.H.T + self.R  # Residual covariance
        K = self.P @ self.H.T @ np.linalg.inv(S)  # Kalman gain

        self.x = self.x + (K @ y)
        I = np.eye(4, dtype=np.float64)
        self.P = (I - K @ self.H) @ self.P

    @property
    def position(self) -> Tuple[float, float]:
        return float(self.x[0]), float(self.x[1])

    @property
    def velocity(self) -> Tuple[float, float]:
        return float(self.x[2]), float(self.x[3])
