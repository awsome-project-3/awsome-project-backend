# YOLO 자리 확인 모델 경량화

응시자 웹캠 화면에서 착석자가 보이는지 판정하는 YOLO 모델을 FP32 ONNX로 변환하고, 정적 INT8로 양자화해 성능을 비교한 도구다. 데이터 수집, 문제 해결, 조명별 분석의 자세한 기록은 [YOLO 자리 확인 모델 설계 결정](../../.github/docs/yolo/decisions.md)에 있다.

## 채택 모델

| 항목 | 값 |
| --- | --- |
| 배포 모델 | `yolov8n_int8_320.onnx` (3.55MB) |
| 원본 | Ultralytics yolov8n, COCO 사전학습, person = class 0 |
| 변환 | ultralytics 8.4.253 FP32 ONNX export → onnxruntime 1.32.0 정적 INT8 양자화 |
| 입력 | `images` `[1, 3, 320, 320]` float32, letterbox(회색 114), RGB, 0~1 정규화 |
| 출력 | `[1, 84, 2100]` = [cx, cy, w, h, 클래스 80개 점수]. 후처리에서 NMS(IoU 0.45) |
| 판정 | NMS 후 person 점수 0.5 이상인 박스가 있으면 자리 있음 |

## 측정 환경

| 항목 | 값 |
| --- | --- |
| CPU | Intel Core i7-1165G7 @ 2.80GHz (4코어/8스레드) |
| 메모리 | 32GB |
| OS | Windows 10 Pro 22H2 (10.0.19045) |
| Python | 3.12.10 |
| 패키지 | ultralytics 8.4.253, torch 2.16.0+cpu, onnx 1.24.0, onnxruntime 1.32.0, opencv-python 5.1.0, numpy 2.5.5 |
| 추론 조건 | ONNX Runtime CPU, batch 1, intra-op 스레드 4 |

## 비교 결과

평가 이미지 363장(자리 있음 205, 없음 158, 밝음·어두움·역광 포함). 자원 수치는 3회 평균이다. 측정 방법은 [설계 결정 4장](../../.github/docs/yolo/decisions.md#4-비교-결과)을 따른다.

| 모델 | 용량(MB) | 지연 평균(ms) | 지연 p95(ms) | FPS | 메모리(MB) | 정밀도 | 재현율 | 놓친 착석자 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| yolov8n FP32 | 12.72 | 13.20 | 16.01 | 68.1 | 33.9 | 1.000 | 1.000 | 0 |
| **yolov8n INT8** | **3.55** | **8.53** | **10.40** | **98.3** | **26.3** | 1.000 | 1.000 | 0 |
| yolo11n FP32 | 10.62 | 11.60 | 15.07 | 69.4 | 39.3 | 1.000 | 1.000 | 0 |
| yolo11n INT8 | 3.18 | 10.37 | 12.81 | 83.3 | 29.4 | 1.000 | 1.000 | 0 |
| yolo26n FP32 | 9.80 | 10.19 | 12.70 | 85.8 | 37.1 | 1.000 | 1.000 | 0 |
| yolo26n INT8 | 3.05 | 8.88 | 11.06 | 88.1 | 29.8 | 1.000 | 1.000 | 0 |

## 채택 근거

- **FP32 대신 INT8**: 판정 결과가 FP32와 같고(정밀도·재현율 1.000), yolov8n 기준 지연 −35%, FPS +44%, 메모리 −22%, 용량 −72%다. INT8과 FP32의 person 점수 차이는 평균 0.013이다.
- **INT8 중 yolov8n**: 세 INT8 모델의 정확도가 같아 속도·메모리·양자화 효과·점수 여유로 골랐다. yolov8n INT8이 지연·FPS·메모리 모두 가장 좋고, FP32 대비 지연 감소(−35%)가 가장 크다(yolo26n −13%, yolo11n −11%). 판정 기준값 0.5와의 여유도 present 최저 0.77, absent 최고 0.35로 넉넉하다.
- **INT8 양자화 설정 주의**: 출력 텐서에 박스 좌표(0~320)와 점수(0~1)가 함께 있어, 그대로 양자화하면 점수가 두 값으로 뭉개진다. 출력부 끝 노드를 양자화에서 빼고 FP32로 남겨 해결했다([설계 결정 3.1절](../../.github/docs/yolo/decisions.md#31-int8-출력-점수가-0-또는-13-이상으로만-나옴)).
- 이 결과는 PC CPU 네이티브 ONNX Runtime 기준이다. 배포 환경인 브라우저 onnxruntime-web(WASM)에서는 따로 확인한다.

## 재현

데이터(영상·이미지·모델)는 얼굴이 담겨 있어 저장소에 넣지 않는다. 아래 명령의 `D:/yolo-data`는 데이터 루트다.

```
D:/yolo-data/
├── clips/    원본 영상 {사람}_{조명}_{라벨}_{용도}.mp4
├── eval/     평가 이미지 + labels.csv
├── calib/    양자화 보정 이미지
├── weights/  ultralytics .pt 가중치(자동 다운로드)
├── models/   ONNX 모델과 export·quantize manifest
└── results/  benchmark.json, benchmark.md
```

1. 환경 구성(백엔드 `.venv`와 분리)

   ```bash
   python -m venv tools/vision/.venv
   tools/vision/.venv/Scripts/python -m pip install -r tools/vision/requirements.txt
   tools/vision/.venv/Scripts/python -m pip install -r tools/vision/requirements-export.txt --extra-index-url https://download.pytorch.org/whl/cpu
   ```

2. 영상에서 평가·보정 이미지 추출(0.5초 간격, 앞 2초 제외)

   ```bash
   tools/vision/.venv/Scripts/python tools/vision/extract_frames.py --root D:/yolo-data --interval 0.5
   ```

3. FP32 ONNX 변환(`format=onnx, imgsz=320, dynamic=False, simplify=True`)

   ```bash
   tools/vision/.venv/Scripts/python tools/vision/export_onnx.py --root D:/yolo-data
   ```

4. 정적 INT8 양자화(QDQ, 가중치 QInt8 채널별, 활성값 QUInt8, MinMax, 출력부 끝 노드 제외)

   ```bash
   tools/vision/.venv/Scripts/python tools/vision/quantize.py --root D:/yolo-data
   ```

5. 성능 측정(예열 10회 후 200회, 3회 반복). 다른 프로그램을 끈 상태에서 실행한다

   ```bash
   tools/vision/.venv/Scripts/python tools/vision/benchmark.py --root D:/yolo-data --repeat 3
   ```

`--models yolov8n`처럼 모델을 골라 실행할 수 있다. 각 단계의 설정과 버전은 `models/export_manifest.json`, `models/quantize_manifest.json`, `results/benchmark.json`에 기록된다.

## 라이선스

Ultralytics YOLO 가중치와 라이브러리는 AGPL-3.0이다. 서비스로 배포할 때 라이선스 조건을 확인한다.
