"""Face detection (Haar cascade) + recognition (LBPH).

Why LBPH?
* Bundled with ``opencv-contrib-python`` - works on Windows with no native
  toolchain, unlike ``dlib`` / ``face_recognition``.
* Plenty fast and accurate enough for an in-house attendance roster (tens to
  low-hundreds of people).
* Confidence value is a distance metric: smaller == better match. The
  ``FACE_CONFIDENCE_THRESHOLD`` from :mod:`config` rejects unknown faces.

Storage
-------
* Each registered employee gets a folder under ``data/faces/<code>/``.
* Each captured sample is encrypted via :class:`SecurityManager` and stored as
  ``sample_<n>.enc``.
* The trained model lives at ``data/models/lbph.yml`` plus a label map JSON.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

import config
from app.security import SecurityManager


@dataclass
class DetectedFace:
    x: int
    y: int
    w: int
    h: int
    label_id: Optional[int]
    confidence: Optional[float]
    employee_code: Optional[str]

    @property
    def is_match(self) -> bool:
        return (
            self.label_id is not None
            and self.confidence is not None
            and self.confidence <= config.FACE_CONFIDENCE_THRESHOLD
        )


class FaceEngine:
    """Wraps OpenCV's Haar cascade detector and LBPH face recognizer."""

    def __init__(self, security: SecurityManager) -> None:
        self.security = security
        cascade_path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
        self.detector = cv2.CascadeClassifier(str(cascade_path))
        if self.detector.empty():
            raise RuntimeError("Could not load Haar cascade for face detection.")

        self.recognizer = cv2.face.LBPHFaceRecognizer_create()
        self._labels: Dict[int, str] = {}  # label_id -> employee_code
        self._trained = False
        self._load_model()

    # ------------------------------------------------------------- detection
    def detect_faces(self, frame_bgr: np.ndarray) -> List[Tuple[int, int, int, int]]:
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        gray = cv2.equalizeHist(gray)
        faces = self.detector.detectMultiScale(
            gray,
            scaleFactor=config.FACE_DETECTION_SCALE_FACTOR,
            minNeighbors=config.FACE_DETECTION_MIN_NEIGHBORS,
            minSize=config.FACE_MIN_SIZE,
        )
        return [(int(x), int(y), int(w), int(h)) for (x, y, w, h) in faces]

    @staticmethod
    def crop_face(frame_bgr: np.ndarray, box: Tuple[int, int, int, int]) -> np.ndarray:
        x, y, w, h = box
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        face = gray[y : y + h, x : x + w]
        face = cv2.equalizeHist(face)
        face = cv2.resize(face, config.FACE_IMAGE_SIZE)
        return face

    # --------------------------------------------------------- enrollment
    def save_sample(self, employee_code: str, sample_index: int, face_gray: np.ndarray) -> Path:
        emp_dir = config.FACES_DIR / employee_code
        emp_dir.mkdir(parents=True, exist_ok=True)
        ok, buf = cv2.imencode(".png", face_gray)
        if not ok:
            raise RuntimeError("Failed to encode face sample.")
        encrypted = self.security.encrypt_bytes(buf.tobytes())
        out_path = emp_dir / f"sample_{sample_index:03d}.enc"
        out_path.write_bytes(encrypted)
        return out_path

    def delete_employee_samples(self, employee_code: str) -> None:
        emp_dir = config.FACES_DIR / employee_code
        if not emp_dir.exists():
            return
        for p in emp_dir.iterdir():
            try:
                p.unlink()
            except OSError:
                pass
        try:
            emp_dir.rmdir()
        except OSError:
            pass

    # --------------------------------------------------------------- training
    def _load_encrypted_samples(self, emp_dir: Path) -> List[np.ndarray]:
        samples: List[np.ndarray] = []
        for path in sorted(emp_dir.glob("sample_*.enc")):
            try:
                data = self.security.decrypt_bytes(path.read_bytes())
            except Exception:
                continue
            arr = np.frombuffer(data, dtype=np.uint8)
            img = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
            if img is not None:
                samples.append(img)
        return samples

    def train_from_disk(self, label_map: Dict[int, str]) -> bool:
        """(Re)train the LBPH model from all on-disk samples.

        ``label_map`` is {label_id: employee_code}. Employees without samples
        on disk are silently skipped.
        """
        faces: List[np.ndarray] = []
        labels: List[int] = []
        active_map: Dict[int, str] = {}
        for label_id, code in label_map.items():
            emp_dir = config.FACES_DIR / code
            if not emp_dir.exists():
                continue
            samples = self._load_encrypted_samples(emp_dir)
            if not samples:
                continue
            faces.extend(samples)
            labels.extend([label_id] * len(samples))
            active_map[label_id] = code

        if not faces:
            self._trained = False
            self._labels = {}
            if config.LBPH_MODEL_PATH.exists():
                config.LBPH_MODEL_PATH.unlink()
            if config.LABEL_MAP_PATH.exists():
                config.LABEL_MAP_PATH.unlink()
            return False

        self.recognizer = cv2.face.LBPHFaceRecognizer_create()
        self.recognizer.train(faces, np.array(labels))
        self.recognizer.write(str(config.LBPH_MODEL_PATH))
        config.LABEL_MAP_PATH.write_text(
            json.dumps({str(k): v for k, v in active_map.items()}, indent=2),
            encoding="utf-8",
        )
        self._labels = active_map
        self._trained = True
        return True

    def _load_model(self) -> None:
        if not (config.LBPH_MODEL_PATH.exists() and config.LABEL_MAP_PATH.exists()):
            return
        try:
            self.recognizer.read(str(config.LBPH_MODEL_PATH))
            raw = json.loads(config.LABEL_MAP_PATH.read_text(encoding="utf-8"))
            self._labels = {int(k): v for k, v in raw.items()}
            self._trained = True
        except Exception:
            self._trained = False
            self._labels = {}

    @property
    def is_trained(self) -> bool:
        return self._trained

    @property
    def known_codes(self) -> List[str]:
        return list(self._labels.values())

    # ---------------------------------------------------------- recognition
    def recognize(self, frame_bgr: np.ndarray) -> List[DetectedFace]:
        boxes = self.detect_faces(frame_bgr)
        results: List[DetectedFace] = []
        for box in boxes:
            face = self.crop_face(frame_bgr, box)
            label_id: Optional[int] = None
            confidence: Optional[float] = None
            code: Optional[str] = None
            if self._trained:
                try:
                    pred_label, pred_conf = self.recognizer.predict(face)
                    label_id = int(pred_label)
                    confidence = float(pred_conf)
                    if confidence <= config.FACE_CONFIDENCE_THRESHOLD:
                        code = self._labels.get(label_id)
                    else:
                        label_id = None  # treat as unknown
                except cv2.error:
                    pass
            x, y, w, h = box
            results.append(
                DetectedFace(
                    x=x,
                    y=y,
                    w=w,
                    h=h,
                    label_id=label_id,
                    confidence=confidence,
                    employee_code=code,
                )
            )
        return results
