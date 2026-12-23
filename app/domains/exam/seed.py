"""모의시험 문항과 자리 확인 모델 버전을 DB에 적재하는 명령줄 도구.

    python -m app.domains.exam.seed exam --file s3://버킷/exam/aws-saa/exam-1.json [--publish] [--update]
    python -m app.domains.exam.seed model [--name yolov8n-int8-v1] [--file 모델.onnx]

- exam: 문항 원본(JSON)을 exams·exam_questions·exam_options에 넣는다. 원본은 정답이 들어 있어 git에 두지 않고
  비공개 S3 버킷에 둔다(--file s3://...). 로컬 파일 경로도 받는다.
  생성 문항은 검수 전이므로 기본 상태는 DRAFT이고, --publish를 주면 PUBLISHED로 넣는다.
  같은 강의에 같은 제목의 시험이 있으면 건너뛴다. --update를 주면 그 시험의 문항 지문, 단원, 선택지 본문, 해설을
  원본대로 고친다. ID가 그대로라 지난 응시 기록은 유지된다. 정답·채점 여부·문항 수·선택지 구성이 바뀌면 지난
  점수와 어긋나므로 아무것도 고치지 않고 멈춘다. 이런 수정은 제목을 바꿔 새 시험으로 넣는다.
- model: vision_model_versions에 배포 모델을 등록하고 배포 대상(is_deploy_target)을 이 모델 하나로 둔다.
  이름은 브라우저가 Heartbeat·응시 시작에 보내는 model_version과 같아야 한다.
"""

import argparse
import json
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from sqlalchemy import column, insert, select, table, update
from sqlalchemy.orm import Session

from app.db.session import get_session_factory

ROOT = Path(__file__).resolve().parents[3]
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
    column("id"),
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


def load_exam(source: str) -> dict[str, Any]:
    """s3://버킷/키 또는 로컬 경로에서 문항 원본을 읽는다."""
    if source.startswith("s3://"):
        import boto3

        bucket, _, key = source.removeprefix("s3://").partition("/")
        if not bucket or not key:
            raise SystemExit(f"S3 경로가 잘못됐습니다: {source} (s3://버킷/키)")
        body = boto3.client("s3").get_object(Bucket=bucket, Key=key)["Body"].read()
        return json.loads(body.decode("utf-8"))
    return json.loads(Path(source).read_text(encoding="utf-8"))


def _explanation(question: dict[str, Any], option: dict[str, Any]) -> str | None:
    # 시험 데이터의 해설은 문항 단위라 정답 선택지에만 넣는다. 선택지에 해설이 있으면 그 값을 쓴다
    return option.get("explanation") or (question.get("explanation") if option["is_correct"] else None)


def _chapter_ids(db: Session, course_id: int, data: dict[str, Any]) -> dict[int, int]:
    chapters = dict(
        db.execute(select(chapters_t.c.chapter_no, chapters_t.c.id).where(chapters_t.c.course_id == course_id)).all()
    )
    for q in data["questions"]:
        if q["chapter"] not in chapters:
            raise SystemExit(f"문항 {q['question_no']}: {q['chapter']}단원이 강의에 없습니다.")
    return chapters


def seed_exam(db: Session, data: dict[str, Any], publish: bool, update_existing: bool = False) -> str:
    course = db.execute(
        select(courses_t.c.id, courses_t.c.instructor_id).where(courses_t.c.code == data["course"].upper())
    ).first()
    if course is None:
        raise SystemExit(f"강의 {data['course'].upper()}가 없습니다. 강의를 먼저 적재하세요.")
    chapters = _chapter_ids(db, course.id, data)
    existing = db.scalar(select(exams_t.c.id).where(exams_t.c.course_id == course.id, exams_t.c.title == data["title"]))
    if existing is not None:
        if update_existing:
            return update_exam(db, existing, data, chapters, publish)
        return f"이미 있음: exams.id={existing} ({data['title']}). 고치려면 --update를 주세요."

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
                    "explanation": _explanation(q, o),
                }
                for o in q["options"]
            ],
        )
    db.commit()
    scored = sum(1 for q in data["questions"] if q["scored"])
    return f"적재: exams.id={exam_id}, 문항 {len(data['questions'])}개(채점 {scored}), 상태 {'PUBLISHED' if publish else 'DRAFT'}"


def update_exam(db: Session, exam_id: int, data: dict[str, Any], chapters: dict[int, int], publish: bool) -> str:
    """기존 시험의 문구·단원·해설을 원본대로 고친다. 채점 결과가 바뀌는 수정이 하나라도 있으면 아무것도 고치지 않는다."""
    rows = db.execute(
        select(
            questions_t.c.id.label("question_id"),
            questions_t.c.question_no,
            questions_t.c.chapter_id,
            questions_t.c.stem,
            questions_t.c.is_scored,
            options_t.c.id.label("option_id"),
            options_t.c.label,
            options_t.c.body,
            options_t.c.is_correct,
            options_t.c.explanation,
        )
        .join(options_t, options_t.c.question_id == questions_t.c.id)
        .where(questions_t.c.exam_id == exam_id)
    ).all()
    current: dict[int, dict[str, Any]] = {}
    for r in rows:
        q = current.setdefault(
            r.question_no,
            {"id": r.question_id, "chapter_id": r.chapter_id, "stem": r.stem, "scored": r.is_scored, "options": {}},
        )
        q["options"][r.label.strip()] = r

    errors: list[str] = []
    new_nos = {q["question_no"] for q in data["questions"]}
    if new_nos != set(current):
        errors.append(f"문항 번호가 다릅니다(DB {len(current)}개, 원본 {len(new_nos)}개)")
    question_updates: list[dict[str, Any]] = []
    option_updates: list[dict[str, Any]] = []
    for q in data["questions"]:
        old = current.get(q["question_no"])
        if old is None:
            continue
        no = q["question_no"]
        labels = {o["label"] for o in q["options"]}
        if labels != set(old["options"]):
            errors.append(f"문항 {no}: 선택지 구성이 다릅니다")
            continue
        if {o["label"] for o in q["options"] if o["is_correct"]} != {
            label for label, o in old["options"].items() if o.is_correct
        }:
            errors.append(f"문항 {no}: 정답이 다릅니다")
        if q["scored"] != old["scored"]:
            errors.append(f"문항 {no}: 채점 여부가 다릅니다")
        chapter_id = chapters[q["chapter"]]
        if q["stem"] != old["stem"] or chapter_id != old["chapter_id"]:
            question_updates.append({"id": old["id"], "stem": q["stem"], "chapter_id": chapter_id})
        for o in q["options"]:
            row = old["options"][o["label"]]
            explanation = _explanation(q, o)
            if o["body"] != row.body or explanation != row.explanation:
                option_updates.append({"id": row.option_id, "body": o["body"], "explanation": explanation})
    if errors:
        raise SystemExit(
            "채점 결과가 바뀌는 수정이라 고치지 않았습니다. 제목을 바꿔 새 시험으로 넣으세요.\n- " + "\n- ".join(errors)
        )

    for v in question_updates:
        db.execute(
            update(questions_t).where(questions_t.c.id == v["id"]).values(stem=v["stem"], chapter_id=v["chapter_id"])
        )
    for v in option_updates:
        db.execute(
            update(options_t).where(options_t.c.id == v["id"]).values(body=v["body"], explanation=v["explanation"])
        )
    status = ""
    if publish:
        db.execute(update(exams_t).where(exams_t.c.id == exam_id).values(status="PUBLISHED"))
        status = ", 상태 PUBLISHED"
    db.commit()
    return f"수정: exams.id={exam_id}, 문항 {len(question_updates)}개, 선택지 {len(option_updates)}개{status}"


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
    exam.add_argument("--file", required=True, help="문항 원본. s3://버킷/키 또는 로컬 경로")
    exam.add_argument("--publish", action="store_true", help="PUBLISHED로 적재(검수를 마친 경우)")
    exam.add_argument("--update", action="store_true", help="같은 제목의 시험이 있으면 문구·단원·해설을 고침")
    model = sub.add_parser("model", help="자리 확인 모델 버전 등록")
    model.add_argument("--name", default=DEFAULT_MODEL_NAME)
    model.add_argument("--s3-key", default=DEFAULT_MODEL_KEY)
    model.add_argument("--precision", default="INT8", choices=["INT8", "FP32"])
    model.add_argument("--file", type=Path, help="파일 크기를 기록할 로컬 모델 파일")
    args = parser.parse_args()

    with get_session_factory()() as db:
        if args.command == "exam":
            print(seed_exam(db, load_exam(args.file), args.publish, args.update))
        else:
            print(seed_model(db, args.name, args.s3_key, args.precision, args.file))


if __name__ == "__main__":
    main()
