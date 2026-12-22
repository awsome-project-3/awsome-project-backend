"""웹캠 클립에서 평가셋(eval)·보정셋(calib) 프레임을 추출한다.

입력 파일 이름 규칙: {사람}_{조명}_{라벨}_{용도}.mp4
  - 조명: bright | dark | backlight
  - 라벨: present | absent
  - 용도: eval | calib
    지침서(13) 측정 준비: 같은 촬영 장면의 연속 프레임이 보정용과 평가용에 나뉘어
    들어가지 않도록 촬영 단위로 분리한다. 그래서 영상 하나는 한 용도에만 쓴다.
  - 카메라 앱이 붙이는 " (2)" 같은 접미사는 별도 원본으로 취급한다.
  - 같은 규칙의 .jpg/.png 사진은 그대로 복사한다.
  - 규칙에 맞지 않는 파일(예: WIN_...mp4)은 건너뛰고 목록으로 알려준다.

출력:
  {root}/eval/*.jpg, {root}/calib/*.jpg
  {root}/eval/labels.csv, {root}/calib/labels.csv

사용 예:
  pip install -r tools/vision/requirements.txt
  python tools/vision/extract_frames.py --root D:/yolo-data
  python tools/vision/extract_frames.py --root D:/yolo-data --lighting-interval dark=0.5 --lighting-interval backlight=0.5
"""

import argparse
import csv
import re
import shutil
from collections import Counter
from pathlib import Path

import cv2

NAME_PATTERN = re.compile(
    r"^(?P<person>[a-z0-9]+)_(?P<lighting>bright|dark|backlight)_"
    r"(?P<label>present|absent)_(?P<split>eval|calib)(?: \((?P<dup>\d+)\))?$"
)
VIDEO_EXTS = {".mp4", ".mov", ".avi", ".mkv"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png"}
SPLITS = ("eval", "calib")


def write_jpg(path: Path, frame) -> None:
    # cv2.imwrite는 Windows 비ASCII 경로에서 실패하므로 인코딩 후 직접 쓴다
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 95])
    if not ok:
        raise RuntimeError(f"JPEG 인코딩 실패: {path}")
    buf.tofile(str(path))


def extract_video(src: Path, dst_dir: Path, stem: str, interval: float, trim_start: float) -> list[str]:
    """interval초마다 1장씩 저장한다. 앞 trim_start초는 버린다(노출 안정화·녹화 버튼 조작)."""
    cap = cv2.VideoCapture(str(src))
    if not cap.isOpened():
        raise RuntimeError(f"영상을 열 수 없음: {src}")
    saved: list[str] = []
    next_t = trim_start
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            t = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
            if t + 1e-6 < next_t:
                continue
            next_t += interval
            name = f"{stem}_{len(saved) + 1:03d}.jpg"
            write_jpg(dst_dir / name, frame)
            saved.append(name)
    finally:
        cap.release()
    return saved


def main() -> None:
    parser = argparse.ArgumentParser(description="웹캠 클립에서 eval/calib 프레임 추출")
    parser.add_argument("--root", type=Path, required=True, help="clips 폴더를 가진 데이터 루트 (예: D:/yolo-data)")
    parser.add_argument("--interval", type=float, default=1.0, help="추출 간격(초), 기본 1.0")
    parser.add_argument("--trim-start", type=float, default=2.0, help="영상 앞부분 버릴 시간(초), 기본 2.0")
    parser.add_argument(
        "--lighting-interval", action="append", default=[], metavar="조명=초",
        help="조명별 추출 간격 덮어쓰기, 여러 번 지정 가능 (예: --lighting-interval dark=0.5)",
    )
    args = parser.parse_args()
    lighting_interval = {k: float(v) for k, v in (item.split("=", 1) for item in args.lighting_interval)}

    clips_dir = args.root / "clips"
    if not clips_dir.is_dir():
        raise SystemExit(f"clips 폴더가 없음: {clips_dir}")
    for split in SPLITS:
        (args.root / split).mkdir(exist_ok=True)

    rows: dict[str, list[dict]] = {split: [] for split in SPLITS}
    skipped: list[str] = []

    for src in sorted(clips_dir.iterdir()):
        ext = src.suffix.lower()
        m = NAME_PATTERN.match(src.stem)
        if not src.is_file() or ext not in VIDEO_EXTS | IMAGE_EXTS or not m:
            skipped.append(src.name)
            continue

        split = m["split"]
        stem = f"{m['person']}_{m['lighting']}_{m['label']}"
        if m["dup"]:
            stem += f"_d{m['dup']}"

        dst_dir = args.root / split
        if ext in VIDEO_EXTS:
            interval = lighting_interval.get(m["lighting"], args.interval)
            names = extract_video(src, dst_dir, stem, interval, args.trim_start)
        else:
            name = f"{stem}_img.jpg" if ext in {".jpg", ".jpeg"} else f"{stem}_img{ext}"
            shutil.copyfile(src, dst_dir / name)
            names = [name]

        print(f"{src.name} -> {split}/ {len(names)}장")
        for name in names:
            rows[split].append({
                "filename": name,
                "person": m["person"],
                "lighting": m["lighting"],
                "label": m["label"],
                "source": src.name,
            })

    for split in SPLITS:
        with open(args.root / split / "labels.csv", "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=["filename", "person", "lighting", "label", "source"])
            writer.writeheader()
            writer.writerows(rows[split])

    print("\n[요약] 용도 / 조명 / 라벨: 장수")
    for split in SPLITS:
        counts = Counter((r["lighting"], r["label"]) for r in rows[split])
        for (lighting, label), n in sorted(counts.items()):
            print(f"  {split:5} / {lighting:9} / {label:7}: {n}")
        by_label = Counter(r["label"] for r in rows[split])
        print(f"  {split:5} 합계: present {by_label['present']}, absent {by_label['absent']}")

    if skipped:
        print("\n[건너뜀] 이름 규칙에 맞지 않는 파일:")
        for name in skipped:
            print(f"  {name}")


if __name__ == "__main__":
    main()
