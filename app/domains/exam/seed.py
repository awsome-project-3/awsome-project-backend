"""모의시험 문항과 자리 확인 모델 버전을 DB에 적재하는 명령줄 도구.

    python -m app.domains.exam.seed exam [--file content/aws-saa/exam/exam-1.json] [--publish]
    python -m app.domains.exam.seed model [--name yolov8n-int8-v1] [--file 모델.onnx]

- exam: 문항 원본(JSON)을 exams·exam_questions·exam_options에 넣는다. 같은 강의에 같은 제목의 시험이
  있으면 건너뛴다. 생성 문항은 검수 전이므로 기본 상태는 DRAFT이고, --publish를 주면 PUBLISHED로 넣는다.
- model: vision_model_versions에 배포 모델을 등록하고 배포 대상(is_deploy_target)을 이 모델 하나로 둔다.
  이름은 브라우저가 Heartbeat·응시 시작에 보내는 model_version과 같아야 한다.
"""

import argparse
import json
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import column, insert, select, table, update
from sqlalchemy.orm import Session

from app.db.session import get_session_factory

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_EXAM = ROOT / "content" / "aws-saa" / "exam" / "exam-1.json"
DEFAULT_MODEL_NAME = "yolov8n-int8-v1"
# 프론트엔드가 내려받는 경로(awsome-project-frontend/public/models/)
DEFAULT_MODEL_KEY = "models/yolov8n_int8_320.onnx"

courses_t = table("courses", column("id"), column("code"), column("instructor_id"))
chapters_t = table("chapters", column("id"), column("course_id"), column("chapter_no"))
exams_t = table(
    "exams",
    column("id"),
    column("course_id"),
    column("created_by"),
    column("title"),
    column("question_count"),
    column("time_limit_min"),
    column("status"),
)
questions_t = table(
    "exam_questions",
    column("id"),
    column("exam_id"),
    column("chapter_id"),
    column("question_no"),
    column("stem"),
    column("is_scored"),
)
options_t = table(
    "exam_options",
    column("question_id"),
    column("label"),
    column("body"),
    column("is_correct"),
    column("explanation"),
)
models_t = table(
    "vision_model_versions",
    column("id"),
    column("name"),
    column("precision_type"),
    column("s3_key"),
    column("file_size"),
    column("is_deploy_target"),
)


def seed_exam(db: Session, path: Path, publish: bool) -> str:
    data = json.loads(path.read_text(encoding="utf-8"))
    course = db.execute(
        select(courses_t.c.id, courses_t.c.instructor_id).where(courses_t.c.code == data["course"].upper())
    ).first()
    if course is None:
        raise SystemExit(f"강의 {data['course'].upper()}가 없습니다. 강의를 먼저 적재하세요.")
    existing = db.scalar(
        select(exams_t.c.id).where(exams_t.c.course_id == course.id, exams_t.c.title == data["title"])
    )
    if existing is not None:
        return f"이미 있음: exams.id={existing} ({data['title']})"

    chapters = dict(
        db.execute(
            select(chapters_t.c.chapter_no, chapters_t.c.id).where(chapters_t.c.course_id == course.id)
        ).all()
    )
    exam_id = db.scalar(
        insert(exams_t)
        .values(
            course_id=course.id,
            created_by=course.instructor_id,
            title=data["title"],
            question_count=len(data["questions"]),
            time_limit_min=data["time_limit_min"],
            status="PUBLISHED" if publish else "DRAFT",
        )
        .returning(exams_t.c.id)
    )
    for q in data["questions"]:
        if q["chapter"] not in chapters:
            raise SystemExit(f"문항 {q['question_no']}: {q['chapter']}단원이 강의에 없습니다.")
        question_id = db.scalar(
            insert(questions_t)
            .values(
                exam_id=exam_id,
                chapter_id=chapters[q["chapter"]],
                question_no=q["question_no"],
                stem=q["stem"],
                is_scored=q["scored"],
            )
            .returning(questions_t.c.id)
        )
        db.execute(
            insert(options_t),
            [
                {
                    "question_id": question_id,
                    "label": o["label"],
                    "body": o["body"],
                    "is_correct": o["is_correct"],
                    # 시험 데이터의 해설은 문항 단위라 정답 선택지에만 넣는다
                    "explanation": o.get("explanation") or (q.get("explanation") if o["is_correct"] else None),
                }
                for o in q["options"]
            ],
        )
    db.commit()
    scored = sum(1 for q in data["questions"] if q["scored"])
    return f"적재: exams.id={exam_id}, 문항 {len(data['questions'])}개(채점 {scored}), 상태 {'PUBLISHED' if publish else 'DRAFT'}"


def seed_model(db: Session, name: str, s3_key: str, precision: str, file: Path | None) -> str:
    file_size = file.stat().st_size if file else 0
    model_id = db.scalar(select(models_t.c.id).where(models_t.c.name == name))
    db.execute(update(models_t).values(is_deploy_target=False))
    if model_id is None:
        model_id = db.scalar(
            insert(models_t)
            .values(name=name, precision_type=precision, s3_key=s3_key, file_size=file_size, is_deploy_target=True)
            .returning(models_t.c.id)
        )
        action = "등록"
    else:
        values: dict[str, object] = {"is_deploy_target": True, "s3_key": s3_key, "precision_type": precision}
        if file:
            values["file_size"] = file_size
        db.execute(update(models_t).where(models_t.c.id == model_id).values(**values))
        action = "갱신"
    db.commit()
    return f"{action}: vision_model_versions.id={model_id} ({name}, 배포 대상)"


def main() -> None:
    load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    exam = sub.add_parser("exam", help="모의시험 문항 적재")
    exam.add_argument("--file", type=Path, default=DEFAULT_EXAM)
    exam.add_argument("--publish", action="store_true", help="PUBLISHED로 적재(검수를 마친 경우)")
    model = sub.add_parser("model", help="자리 확인 모델 버전 등록")
    model.add_argument("--name", default=DEFAULT_MODEL_NAME)
    model.add_argument("--s3-key", default=DEFAULT_MODEL_KEY)
    model.add_argument("--precision", default="INT8", choices=["INT8", "FP32"])
    model.add_argument("--file", type=Path, help="파일 크기를 기록할 로컬 모델 파일")
    args = parser.parse_args()

    with get_session_factory()() as db:
        if args.command == "exam":
            print(seed_exam(db, args.file, args.publish))
        else:
            print(seed_model(db, args.name, args.s3_key, args.precision, args.file))


if __name__ == "__main__":
    main()
