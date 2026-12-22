"""YOLO 전처리·후처리 공통 모듈.

보정(quantize.py), 평가·측정(benchmark.py)이 같은 함수를 써야 FP32·INT8 비교가 공정하다.
브라우저(onnxruntime-web) 구현도 이 규칙과 같게 맞춘다.

- 전처리: 비율 유지 리사이즈 + 회색(114) 여백(letterbox), BGR→RGB, 0~1 정규화, NCHW float32
- 후처리: 출력 (1, 84, N)에서 person(class 0) 점수를 읽고 NMS를 거친다. 판정은 최대 person 점수 >= 기준값
"""

import re
from pathlib import Path

import cv2
import numpy as np

PERSON_CLASS = 0
NAME_PATTERN = re.compile(r"_(?P<lighting>bright|dark|backlight)_(?P<label>present|absent)_")
IMAGE_EXTS = {".jpg", ".jpeg", ".png"}


def read_image(path: Path) -> np.ndarray:
    # cv2.imread는 Windows 비ASCII 경로에서 실패하므로 바이트로 읽어 디코딩한다
    img = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"이미지를 읽을 수 없음: {path}")
    return img


def preprocess(img_bgr: np.ndarray, size: int) -> np.ndarray:
    h, w = img_bgr.shape[:2]
    r = size / max(h, w)
    nh, nw = round(h * r), round(w * r)
    canvas = np.full((size, size, 3), 114, np.uint8)
    top, left = (size - nh) // 2, (size - nw) // 2
    canvas[top : top + nh, left : left + nw] = cv2.resize(img_bgr, (nw, nh), interpolation=cv2.INTER_LINEAR)
    return np.ascontiguousarray(canvas[:, :, ::-1].transpose(2, 0, 1)[None], dtype=np.float32) / 255.0


def person_detections(output: np.ndarray, conf: float, iou: float = 0.45) -> list[tuple[float, list[float]]]:
    """person 박스를 (점수, [x, y, w, h]) 목록으로 돌려준다. 좌표는 입력 해상도 기준."""
    pred = output[0]  # (84, N)
    scores = pred[4 + PERSON_CLASS]
    keep = scores >= conf
    if not keep.any():
        return []
    cx, cy, bw, bh = pred[0][keep], pred[1][keep], pred[2][keep], pred[3][keep]
    boxes = np.stack([cx - bw / 2, cy - bh / 2, bw, bh], axis=1).tolist()
    kept_scores = scores[keep].tolist()
    idx = cv2.dnn.NMSBoxes(boxes, kept_scores, conf, iou)
    return [(kept_scores[i], boxes[i]) for i in np.array(idx).flatten()]


def max_person_score(output: np.ndarray) -> float:
    return float(output[0][4 + PERSON_CLASS].max())


def list_images(folder: Path) -> list[tuple[Path, str, str]]:
    """(경로, 라벨, 조명) 목록. 라벨·조명은 파일 이름에서 읽는다."""
    items = []
    for p in sorted(folder.iterdir()):
        if p.suffix.lower() not in IMAGE_EXTS:
            continue
        m = NAME_PATTERN.search(p.name)
        if m:
            items.append((p, m["label"], m["lighting"]))
    return items
