"""FP32·INT8 ONNX 모델의 자원 사용량과 자리 확인 정확도를 측정한다 (지침서 V-4).

실험 1. 자원 사용량
  - 모델 용량: ONNX 파일 크기
  - 추론 지연: 모델 추론(session.run)만. 같은 입력으로 예열 10회 후 200회, 평균과 p95
  - FPS: 전처리 + 추론 + 후처리(NMS) 전체. eval 전체 이미지를 한 바퀴 돈 처리량.
         이미지는 미리 메모리에 디코딩해 두어 디스크 읽기는 제외한다(카메라 프레임과 같은 조건)
  - 메모리: 세션 생성 전 대비, 지연 측정을 마친 뒤의 프로세스 메모리 증가량(MB)
  - CPU 사용률: --cpu-fps(기본 10)로 처리 속도를 고정하고 --cpu-seconds 동안 잰 전체 CPU 대비 사용률(%)
실험 2. 정확도 (자리 있음 = 양성)
  - 판정: person NMS 후 점수 >= --conf 인 박스가 하나라도 있으면 있음
  - 정밀도 = TP / (TP + FP), 재현율 = TP / (TP + FN), 놓친 착석자 = FN
  - 전체와 조명별(bright, dark, backlight)

고정 조건: 같은 PC, ONNX Runtime CPUExecutionProvider, batch 1, 입력 --imgsz, 스레드 --threads.
메모리를 섞이지 않게 재려고 모델마다 별도 프로세스에서 측정한다.
자원 수치는 --repeat(기본 3)회 반복한 평균과 최솟값~최댓값을 적는다.

결과: {root}/results/benchmark.json, {root}/results/benchmark.md

사용 예:
  tools/vision/.venv/Scripts/python tools/vision/benchmark.py --root D:/yolo-data
"""

import argparse
import json
import platform
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import onnxruntime as ort
import psutil

sys.path.insert(0, str(Path(__file__).parent))
from yolo_common import list_images, max_person_score, person_detections, preprocess, read_image  # noqa: E402

DEFAULT_MODELS = ("yolov8n", "yolo11n", "yolo26n")
PRECISIONS = ("fp32", "int8")
LIGHTINGS = ("bright", "dark", "backlight")
RESOURCE_KEYS = ("cpu_percent", "memory_mb", "fps", "latency_ms_mean", "latency_ms_p95")
WARMUP = 10
LATENCY_RUNS = 200


def make_session(path: Path, threads: int) -> ort.InferenceSession:
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = threads
    opts.inter_op_num_threads = 1
    opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    return ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])


def confusion(rows: list[dict]) -> dict:
    tp = sum(r["label"] == "present" and r["pred"] for r in rows)
    fp = sum(r["label"] == "absent" and r["pred"] for r in rows)
    tn = sum(r["label"] == "absent" and not r["pred"] for r in rows)
    fn = sum(r["label"] == "present" and not r["pred"] for r in rows)
    return {
        "tp": tp, "fp": fp, "tn": tn, "fn": fn,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
    }


def measure_one(model_path: Path, eval_dir: Path, imgsz: int, threads: int, conf: float,
                cpu_fps: float, cpu_seconds: float) -> dict:
    proc = psutil.Process()
    images = [(p.name, label, lighting, read_image(p)) for p, label, lighting in list_images(eval_dir)]

    rss_before = proc.memory_info().rss
    sess = make_session(model_path, threads)
    input_name = sess.get_inputs()[0].name

    # 추론 지연: 같은 입력, 예열 후 반복
    x = preprocess(images[0][3], imgsz)
    for _ in range(WARMUP):
        sess.run(None, {input_name: x})
    lat = []
    for _ in range(LATENCY_RUNS):
        t = time.perf_counter()
        sess.run(None, {input_name: x})
        lat.append((time.perf_counter() - t) * 1000)
    memory_mb = (proc.memory_info().rss - rss_before) / 2**20

    # 정확도 + 전체 파이프라인 FPS
    rows = []
    t_all = time.perf_counter()
    for name, label, lighting, img in images:
        out = sess.run(None, {input_name: preprocess(img, imgsz)})[0]
        dets = person_detections(out, conf)
        rows.append({"file": name, "label": label, "lighting": lighting,
                     "pred": bool(dets), "score": max_person_score(out)})
    fps = len(images) / (time.perf_counter() - t_all)

    # 처리 속도 고정 시 CPU 사용률
    interval = 1.0 / cpu_fps
    proc.cpu_percent(None)
    t_end = time.perf_counter() + cpu_seconds
    frames, i = 0, 0
    while time.perf_counter() < t_end:
        t = time.perf_counter()
        img = images[i % len(images)][3]
        person_detections(sess.run(None, {input_name: preprocess(img, imgsz)})[0], conf)
        frames += 1
        i += 1
        rest = interval - (time.perf_counter() - t)
        if rest > 0:
            time.sleep(rest)
    cpu_percent = proc.cpu_percent(None) / psutil.cpu_count()

    return {
        "file": model_path.name,
        "file_size_mb": model_path.stat().st_size / 1e6,
        "latency_ms_mean": float(np.mean(lat)),
        "latency_ms_p95": float(np.percentile(lat, 95)),
        "fps": fps,
        "memory_mb": memory_mb,
        "cpu_percent": cpu_percent,
        "cpu_fps_achieved": frames / cpu_seconds,
        "overall": confusion(rows),
        "by_lighting": {lt: confusion([r for r in rows if r["lighting"] == lt]) for lt in LIGHTINGS},
        "rows": rows,
    }


def fmt(v, digits=3):
    return "N/A" if v is None else f"{v:.{digits}f}"


def to_markdown(meta: dict, results: list[dict]) -> str:
    c = meta["conditions"]
    lines = [
        "# YOLO FP32·INT8 비교",
        "",
        f"측정 시각: {meta['measured_at']}",
        "",
        f"고정 조건: {c['cpu']}, ONNX Runtime {c['onnxruntime']} CPUExecutionProvider, "
        f"입력 {c['imgsz']}×{c['imgsz']}, batch 1, 스레드 {c['threads']}, 판정 기준값 {c['conf']}, "
        f"eval {c['eval_images']}장(present {c['eval_present']}, absent {c['eval_absent']})",
        "",
        "## 실험 1. 자원 사용량",
        "",
        f"| 모델 | 모델 용량(MB) | CPU 사용률(%, {c['cpu_fps']} FPS 고정) | 메모리(MB) | FPS(전체 처리) | 추론 지연 평균(ms) | 추론 지연 p95(ms) |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    def cell(r: dict, key: str, digits: int) -> str:
        lo, hi = r["range"][key]
        return f"{r[key]:.{digits}f} ({lo:.{digits}f}~{hi:.{digits}f})"

    for r in results:
        lines.append(
            f"| {r['label']} | {r['file_size_mb']:.2f} | {cell(r, 'cpu_percent', 1)} | {cell(r, 'memory_mb', 1)} | "
            f"{cell(r, 'fps', 1)} | {cell(r, 'latency_ms_mean', 2)} | {cell(r, 'latency_ms_p95', 2)} |"
        )
    lines.append("")
    lines.append(f"자원 수치는 {results[0]['repeat']}회 측정 평균이고, 괄호는 최솟값~최댓값이다.")
    lines += [
        "",
        "## 실험 2. 정확도 (자리 있음 = 양성)",
        "",
        "| 모델 | 정밀도 | 재현율 | 놓친 착석자(FN) | 오탐(FP) | TP | TN |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in results:
        o = r["overall"]
        lines.append(f"| {r['label']} | {fmt(o['precision'])} | {fmt(o['recall'])} | {o['fn']} | {o['fp']} | {o['tp']} | {o['tn']} |")
    lines += [
        "",
        "### 조명별",
        "",
        "| 모델 | 조명 | 정밀도 | 재현율 | FN | FP | TP | TN |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in results:
        for lt, o in r["by_lighting"].items():
            lines.append(f"| {r['label']} | {lt} | {fmt(o['precision'])} | {fmt(o['recall'])} | {o['fn']} | {o['fp']} | {o['tp']} | {o['tn']} |")
    lines += [
        "",
        "측정 방법: 추론 지연은 session.run만(예열 10회 후 200회). FPS는 전처리+추론+후처리(NMS)로 eval 전체를 한 바퀴 돈 처리량. "
        "메모리는 세션 생성 전 대비 증가량. CPU 사용률은 처리 속도를 고정했을 때 전체 CPU 대비 값.",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="YOLO FP32·INT8 자원 사용량·정확도 측정")
    parser.add_argument("--root", type=Path, required=True, help="데이터 루트 (예: D:/yolo-data)")
    parser.add_argument("--models", nargs="+", default=list(DEFAULT_MODELS))
    parser.add_argument("--imgsz", type=int, default=320)
    parser.add_argument("--threads", type=int, default=4, help="ORT intra-op 스레드 수, 기본 4")
    parser.add_argument("--conf", type=float, default=0.5, help="자리 있음 판정 기준값, 기본 0.5")
    parser.add_argument("--cpu-fps", type=float, default=10.0, help="CPU 사용률 측정 시 고정 처리 속도")
    parser.add_argument("--cpu-seconds", type=float, default=10.0, help="CPU 사용률 측정 시간(초)")
    parser.add_argument("--repeat", type=int, default=3, help="자원 수치 측정 반복 횟수, 기본 3")
    parser.add_argument("--single", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()

    eval_dir = args.root / "eval"
    if args.single:
        result = measure_one(args.single, eval_dir, args.imgsz, args.threads, args.conf, args.cpu_fps, args.cpu_seconds)
        print("RESULT_JSON=" + json.dumps(result, ensure_ascii=False))
        return

    images = list_images(eval_dir)
    targets = [(f"{name} {prec.upper()}", args.root / "models" / f"{name}_{prec}_{args.imgsz}.onnx")
               for name in args.models for prec in PRECISIONS]
    runs: dict[str, list[dict]] = {label: [] for label, _ in targets}
    # 회차마다 모든 모델을 한 번씩 돈다. 발열·백그라운드 부하가 특정 모델에만 몰리지 않게 한다
    for rnd in range(1, args.repeat + 1):
        for label, path in targets:
            print(f"[{rnd}/{args.repeat}] 측정 중: {label}", flush=True)
            cmd = [sys.executable, __file__, "--root", str(args.root), "--single", str(path),
                   "--imgsz", str(args.imgsz), "--threads", str(args.threads), "--conf", str(args.conf),
                   "--cpu-fps", str(args.cpu_fps), "--cpu-seconds", str(args.cpu_seconds)]
            out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", check=True).stdout
            line = next(l for l in out.splitlines() if l.startswith("RESULT_JSON="))
            runs[label].append(json.loads(line.removeprefix("RESULT_JSON=")))

    results = []
    for label, rs in runs.items():
        # 정확도는 회차와 관계없이 같으므로 첫 회차 값을 쓰고, 자원 수치는 회차 평균과 범위를 쓴다
        result = {**rs[0], "label": label, "repeat": len(rs), "range": {}}
        for key in RESOURCE_KEYS:
            values = [r[key] for r in rs]
            result[key] = float(np.mean(values))
            result["range"][key] = [float(min(values)), float(max(values))]
        result["runs"] = [{k: r[k] for k in RESOURCE_KEYS} for r in rs]
        results.append(result)

    cpu_name = platform.processor()
    if platform.system() == "Windows":
        try:
            cpu_name = subprocess.run(
                ["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor).Name"],
                capture_output=True, text=True, check=True,
            ).stdout.strip() or cpu_name
        except (OSError, subprocess.CalledProcessError):
            pass
    meta = {
        "measured_at": datetime.now(UTC).isoformat(),
        "conditions": {
            "cpu": f"{cpu_name} ({psutil.cpu_count(logical=False)}코어/{psutil.cpu_count()}스레드)",
            "onnxruntime": ort.__version__,
            "imgsz": args.imgsz,
            "threads": args.threads,
            "conf": args.conf,
            "cpu_fps": args.cpu_fps,
            "eval_images": len(images),
            "eval_present": sum(1 for _, lab, _ in images if lab == "present"),
            "eval_absent": sum(1 for _, lab, _ in images if lab == "absent"),
        },
    }
    out_dir = args.root / "results"
    out_dir.mkdir(exist_ok=True)
    (out_dir / "benchmark.json").write_text(
        json.dumps({**meta, "results": results}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md = to_markdown(meta, results)
    (out_dir / "benchmark.md").write_text(md, encoding="utf-8")
    print("\n" + md)


if __name__ == "__main__":
    main()
