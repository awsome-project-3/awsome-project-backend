"""FP32 ONNX를 보정 이미지로 정적 INT8 양자화한다 (지침서 V-3).

- 도구: onnxruntime.quantization.quantize_static
- 형식: QDQ, 가중치 QInt8(채널별), 활성값 QUInt8, 보정 방법 MinMax
- 보정 이미지: {root}/calib 전체. 전처리는 yolo_common.preprocess(평가와 동일)
- 설정과 결과는 {root}/models/quantize_manifest.json에 남긴다
- head 꼬리 제외(기본): 출력에서 거꾸로 따라가 마지막 Conv 뒤의 노드(박스 디코딩, Sigmoid, Concat)를
  양자화에서 빼고 FP32로 둔다. 출력 하나에 좌표(0~320)와 점수(0~1)가 함께 있어 범위 하나로 양자화하면
  점수가 0 또는 1.3 이상 두 값으로 뭉개지기 때문이다(yolo/decisions.md 3.1). --no-exclude-head로 끌 수 있다

사용 예:
  tools/vision/.venv/Scripts/python tools/vision/quantize.py --root D:/yolo-data
"""

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import onnx
import onnxruntime as ort
from onnxruntime.quantization import (
    CalibrationDataReader,
    CalibrationMethod,
    QuantFormat,
    QuantType,
    quantize_static,
)
from onnxruntime.quantization.shape_inference import quant_pre_process

sys.path.insert(0, str(Path(__file__).parent))
from yolo_common import list_images, preprocess, read_image  # noqa: E402

DEFAULT_MODELS = ("yolo26n", "yolo11n", "yolov8n")
CALIB_METHODS = {
    "minmax": CalibrationMethod.MinMax,
    "percentile": CalibrationMethod.Percentile,
    "entropy": CalibrationMethod.Entropy,
}


def head_tail_nodes(model_path: Path) -> list[str]:
    """출력에서 거꾸로 따라가며 Conv를 만나기 전까지의 노드 이름을 모은다."""
    graph = onnx.load(str(model_path)).graph
    producer = {out: node for node in graph.node for out in node.output}
    seen: set[str] = set()
    names: list[str] = []
    stack = [o.name for o in graph.output]
    while stack:
        node = producer.get(stack.pop())
        if node is None or node.name in seen:
            continue
        seen.add(node.name)
        if node.op_type == "Conv":
            continue
        names.append(node.name)
        stack.extend(node.input)
    return names


class CalibReader(CalibrationDataReader):
    def __init__(self, images: list[Path], input_name: str, size: int):
        self._iter = ({input_name: preprocess(read_image(p), size)} for p in images)

    def get_next(self):
        return next(self._iter, None)


def main() -> None:
    parser = argparse.ArgumentParser(description="FP32 ONNX를 정적 INT8로 양자화")
    parser.add_argument("--root", type=Path, required=True, help="데이터 루트 (예: D:/yolo-data)")
    parser.add_argument("--models", nargs="+", default=list(DEFAULT_MODELS))
    parser.add_argument("--imgsz", type=int, default=320)
    parser.add_argument("--calib-method", choices=CALIB_METHODS, default="minmax")
    parser.add_argument("--no-exclude-head", action="store_true", help="head 꼬리 노드도 양자화(제외하지 않음)")
    args = parser.parse_args()
    exclude_head = not args.no_exclude_head

    models_dir = args.root / "models"
    calib_images = [p for p, _, _ in list_images(args.root / "calib")]
    if not calib_images:
        raise SystemExit(f"보정 이미지가 없음: {args.root / 'calib'}")
    print(f"보정 이미지 {len(calib_images)}장")

    settings = {
        "quant_format": "QDQ",
        "weight_type": "QInt8",
        "activation_type": "QUInt8",
        "per_channel": True,
        "calibrate_method": args.calib_method,
        "calib_images": len(calib_images),
        "imgsz": args.imgsz,
        "exclude_head_tail": exclude_head,
    }
    results = []
    for name in args.models:
        fp32 = models_dir / f"{name}_fp32_{args.imgsz}.onnx"
        prep = models_dir / f"{name}_fp32_{args.imgsz}_prep.onnx"
        int8 = models_dir / f"{name}_int8_{args.imgsz}.onnx"

        # 양자화 전 shape 추론·그래프 최적화 (ORT 권장 전처리)
        quant_pre_process(str(fp32), str(prep), skip_symbolic_shape=True)
        input_name = ort.InferenceSession(str(prep), providers=["CPUExecutionProvider"]).get_inputs()[0].name
        excluded = head_tail_nodes(prep) if exclude_head else []

        quantize_static(
            str(prep),
            str(int8),
            CalibReader(calib_images, input_name, args.imgsz),
            quant_format=QuantFormat.QDQ,
            weight_type=QuantType.QInt8,
            activation_type=QuantType.QUInt8,
            per_channel=True,
            calibrate_method=CALIB_METHODS[args.calib_method],
            nodes_to_exclude=excluded,
        )
        prep.unlink(missing_ok=True)
        results.append({
            "model": name,
            "fp32_file": fp32.name,
            "int8_file": int8.name,
            "fp32_size": fp32.stat().st_size,
            "int8_size": int8.stat().st_size,
            "excluded_nodes": excluded,
        })
        print(f"  {int8.name}: {fp32.stat().st_size / 1e6:.2f} MB -> {int8.stat().st_size / 1e6:.2f} MB"
              f" (제외 노드 {len(excluded)}개)")

    manifest = {
        "quantized_at": datetime.now(UTC).isoformat(),
        "onnxruntime": ort.__version__,
        "settings": settings,
        "models": results,
    }
    path = models_dir / "quantize_manifest.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"설정 기록: {path}")


if __name__ == "__main__":
    main()
