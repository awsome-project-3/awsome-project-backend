"""사전학습 YOLO nano 가중치를 FP32 ONNX로 내보낸다 (지침서 V-3).

- 비교 대상: yolo26n, yolo11n, yolov8n (COCO 사전학습, person = class 0)
- 입력 해상도는 고정(정적 shape)이다. 브라우저 onnxruntime-web과 정적 INT8 양자화가 다루기 쉽다.
- 가중치(.pt)와 ONNX는 저장소 밖 {root}/weights, {root}/models에 둔다.
- 변환 설정과 결과는 {root}/models/export_manifest.json에 남긴다(변환 명령·설정 저장).

출력 형식(ultralytics 8.4.253 기본 export 기준): 세 모델 모두 (1, 84, N)
  = [cx, cy, w, h, class 80개 점수], imgsz 320이면 N = 2100. 후처리에서 NMS가 필요하다.

사용 예:
  python -m venv tools/vision/.venv
  tools/vision/.venv/Scripts/python -m pip install -r tools/vision/requirements-export.txt
  tools/vision/.venv/Scripts/python tools/vision/export_onnx.py --root D:/yolo-data
"""

import argparse
import json
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path

import onnxruntime as ort
import ultralytics
from ultralytics import YOLO

DEFAULT_MODELS = ("yolo26n", "yolo11n", "yolov8n")


def export_one(name: str, root: Path, imgsz: int, opset: int | None) -> dict:
    weights_dir = root / "weights"
    models_dir = root / "models"
    weights_dir.mkdir(parents=True, exist_ok=True)
    models_dir.mkdir(parents=True, exist_ok=True)

    # ultralytics는 가중치를 현재 폴더에 내려받으므로 weights 폴더에서 실행한다
    cwd = os.getcwd()
    os.chdir(weights_dir)
    try:
        model = YOLO(f"{name}.pt")
        kwargs = {"format": "onnx", "imgsz": imgsz, "dynamic": False, "simplify": True, "half": False}
        if opset is not None:
            kwargs["opset"] = opset
        # export는 상대 경로를 돌려주므로 작업 폴더를 되돌리기 전에 절대 경로로 바꾼다
        exported = Path(model.export(**kwargs)).resolve()
    finally:
        os.chdir(cwd)

    dst = models_dir / f"{name}_fp32_{imgsz}.onnx"
    shutil.move(str(exported), dst)

    sess = ort.InferenceSession(str(dst), providers=["CPUExecutionProvider"])
    inp = sess.get_inputs()[0]
    outs = sess.get_outputs()
    return {
        "model": name,
        "precision": "FP32",
        "file": dst.name,
        "file_size": dst.stat().st_size,
        "imgsz": imgsz,
        "export_args": kwargs,
        "input": {"name": inp.name, "shape": inp.shape, "type": inp.type},
        "outputs": [{"name": o.name, "shape": o.shape} for o in outs],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="YOLO nano 가중치를 FP32 ONNX로 내보내기")
    parser.add_argument("--root", type=Path, required=True, help="데이터 루트 (예: D:/yolo-data)")
    parser.add_argument("--models", nargs="+", default=list(DEFAULT_MODELS), help="내보낼 모델 이름")
    parser.add_argument("--imgsz", type=int, default=320, help="입력 해상도(정사각형), 기본 320")
    parser.add_argument("--opset", type=int, default=None, help="ONNX opset. 생략하면 ultralytics 기본값")
    args = parser.parse_args()

    results = [export_one(name, args.root, args.imgsz, args.opset) for name in args.models]
    manifest = {
        "exported_at": datetime.now(UTC).isoformat(),
        "ultralytics": ultralytics.__version__,
        "onnxruntime": ort.__version__,
        "models": results,
    }
    path = args.root / "models" / "export_manifest.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n[결과]")
    for r in results:
        out_shapes = ", ".join(str(o["shape"]) for o in r["outputs"])
        print(f"  {r['file']:28} {r['file_size'] / 1e6:6.2f} MB  입력 {r['input']['shape']}  출력 {out_shapes}")
    print(f"설정 기록: {path}")


if __name__ == "__main__":
    main()
