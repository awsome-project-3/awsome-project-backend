"""초기 수집, 재처리, 적재 결과 검증용 명령줄 도구.

    python -m app.domains.rag.cli seed-dev
    python -m app.domains.rag.cli ingest [--only aws-01] [--input-dir data/rag/upload]
    python -m app.domains.rag.cli reprocess --version-id 3
    python -m app.domains.rag.cli verify [--top-k 5]
    python -m app.domains.rag.cli chunks [--only aws-01 guide] [--document-id 3]
    python -m app.domains.rag.cli build-content   # content/ 강의 본문 → data/rag/upload/content/

로컬 CLI와 Lambda는 같은 IngestionService를 사용한다.
"""

import argparse
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from sqlalchemy import func, select, true

from app.core.rag_config import Settings, get_settings
from app.db.session import get_session_factory
from app.domains.rag import repository as repo
from app.domains.rag.dev_seed import DEV_ADMIN_EMAIL
from app.domains.rag.models import ChunkEmbedding, Document, DocumentChunk, DocumentVersion
from app.domains.rag.pipeline.embedding import build_embedder
from app.domains.rag.pipeline.html_doc import FetchError, fetch_aws_doc
from app.domains.rag.pipeline.storage import build_storage
from app.domains.rag.pipeline.text import sha256_hex
from app.domains.rag.service import DocumentInput, IngestionError, IngestionService

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_MANIFEST = ROOT / "data" / "rag" / "manifest.jsonl"
DEFAULT_INPUT = ROOT / "data" / "rag" / "upload"
DEFAULT_CONTENT = ROOT / "content" / "aws-saa"
DEFAULT_CONTENT_OUT = DEFAULT_INPUT / "content"
REPORT_DIR = ROOT / "reports"


def load_manifest(path: Path) -> list[dict[str, Any]]:
    entries = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    keys = [e["key"] for e in entries]
    if len(keys) != len(set(keys)):
        raise SystemExit("manifest에 중복 key가 있음")
    return entries


def _write_report(name: str, payload: dict[str, Any]) -> Path:
    REPORT_DIR.mkdir(exist_ok=True)
    path = REPORT_DIR / f"{name}-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _ingestion(settings: Settings) -> IngestionService:
    return IngestionService(get_session_factory(), build_storage(settings), build_embedder(settings), settings)


def _actor(email: str) -> int:
    with get_session_factory()() as s:
        user = repo.get_user_by_email(s, email)
    if user is None or user.role != "ADMIN":
        raise SystemExit(f"actor '{email}'는 존재하는 ADMIN 사용자여야 함")
    return user.id


def cmd_seed_dev(args: argparse.Namespace, settings: Settings) -> int:
    from app.domains.rag.dev_seed import seed_dev

    with get_session_factory().begin() as s:
        course_id = seed_dev(s, settings.rag_course_code)
    print(f"개발용 커리큘럼 시드 완료: course_id={course_id} code={settings.rag_course_code}")
    return 0


def cmd_ingest(args: argparse.Namespace, settings: Settings) -> int:
    ingestion = _ingestion(settings)
    actor_id = _actor(args.actor)
    with get_session_factory()() as s:
        course_id = repo.get_course_id(s, settings.rag_course_code)
    if course_id is None:
        raise SystemExit(f"강의 {settings.rag_course_code} 없음 (로컬에서 seed-dev를 실행하거나 RAG_COURSE_CODE를 설정)")

    report: list[dict[str, Any]] = []
    for entry in load_manifest(Path(args.manifest)):
        if args.only and entry["key"] not in args.only:
            continue
        row: dict[str, Any] = {"key": entry["key"], "task": entry.get("task"), "document_type": entry["document_type"]}
        started = time.perf_counter()
        try:
            # 팀 DDL: documents.chapter_id/section_id NOT NULL. 공통 자료(가이드·샘플)도 manifest에서 task 1.1로 둔다.
            if not entry.get("task"):
                raise IngestionError("manifest 항목에 task(chapter.section) 필요")
            chapter_no, order = (int(x) for x in entry["task"].split("."))
            with get_session_factory()() as s:
                mapped = repo.resolve_task(s, course_id, chapter_no, order)
            if mapped is None:
                raise IngestionError(f"task {entry['task']}에 해당하는 섹션이 강의 {course_id}에서 하나로 정해지지 않음")
            chapter_id, section_id = mapped
            if entry.get("file"):
                path = Path(args.input_dir) / entry["file"]
                if not path.exists():
                    raise IngestionError(f"입력 파일 없음: {entry['file']}")
                data = path.read_bytes()
                file_name = entry["file"]
                content_type = "text/html; charset=utf-8" if file_name.endswith(".html") else "application/pdf"
                if entry.get("sha256") and sha256_hex(data) != entry["sha256"]:
                    row["warning"] = "sha256이 manifest와 다름: 새 버전으로 처리"
                    if not args.accept_changed:
                        raise IngestionError("sha256이 manifest와 다름. 확인 후 --accept-changed로 다시 실행")
            else:
                data = fetch_aws_doc(entry["url"], settings.rag_fetch_allowed_host)
                file_name = entry["url"].rstrip("/").rsplit("/", 1)[-1] or "index.html"
                content_type = "text/html; charset=utf-8"
            doc = DocumentInput(
                course_id=course_id,
                document_type=entry["document_type"],
                title=entry["title"],
                source_type=entry.get("source_type", "AWS_DOC"),
                source_url=entry.get("url"),
                chapter_id=chapter_id,
                section_id=section_id,
            )
            reg = ingestion.register_and_upload(doc, data, file_name, actor_id, content_type)
            row.update(document_id=reg.document_id, version_id=reg.version_id, version_no=reg.version_no, created=reg.created)
            if reg.created and settings.rag_processing_mode == "inline":
                outcome = ingestion.process_object(reg.s3_key)
                row.update(result=outcome.result, stage=outcome.stage, chunks=outcome.chunk_count, error=outcome.message)
            else:
                row.update(result="UPLOADED" if reg.created else f"UNCHANGED({reg.status})")
        except (IngestionError, FetchError, OSError) as exc:
            row.update(result="FAILED", error=str(exc))
        row["seconds"] = round(time.perf_counter() - started, 2)
        report.append(row)
        print(f"{row['key']:<8} {row.get('task') or '-':<5} {row['result']:<22} chunks={row.get('chunks', '-')} "
              f"{row['seconds']}s {row.get('error') or row.get('warning') or ''}")

    by_chapter: dict[str, int] = {}
    for row in report:
        if row["result"] in ("SUCCEEDED", "UPLOADED") or str(row["result"]).startswith("UNCHANGED"):
            common = row["document_type"] in ("EXAM_GUIDE", "SAMPLE_QUESTION")
            bucket = "common" if common or not row.get("task") else row["task"].split(".")[0]
            by_chapter[bucket] = by_chapter.get(bucket, 0) + 1
    failed = [r["key"] for r in report if r["result"] == "FAILED"]
    summary = {"total": len(report), "loaded_by_chapter": by_chapter, "failed": failed}
    path = _write_report("ingest", {"summary": summary, "documents": report, "embedding_model": settings.rag_embedding_model if settings.rag_embedding_backend == "bedrock" else "local-hash-v1"})
    print(json.dumps(summary, ensure_ascii=False), f"\n보고서: {path}")
    return 1 if failed else 0


def cmd_reprocess(args: argparse.Namespace, settings: Settings) -> int:
    ingestion = _ingestion(settings)
    try:
        outcome = ingestion.reprocess(args.version_id, _actor(args.actor))
    except IngestionError as exc:
        print(f"{exc.code}: {exc}")
        return 1
    print(json.dumps(outcome.__dict__, ensure_ascii=False))
    return 0 if outcome.result == "SUCCEEDED" else 1


def cmd_verify(args: argparse.Namespace, settings: Settings) -> int:
    """적재 결과 검증: 벡터 무결성 확인 + manifest probe로 유사도 조회(Hit@K).

    검색 서비스(권한·목적·임계값)가 아니라 적재가 제대로 되었는지만 본다. 질문 검색은 에이전트 담당이다.
    """
    embedder = build_embedder(settings)
    entries = load_manifest(Path(args.manifest))
    titles = {e["title"]: e["key"] for e in entries}
    with get_session_factory()() as s:
        active = s.execute(
            select(DocumentVersion.id, Document.title)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(DocumentVersion.is_active)
        ).all()
        integrity = []
        for version_id, title in active:
            total, embedded = repo.count_embedded_chunks(s, version_id, embedder.model, embedder.dim)
            integrity.append({"key": titles.get(title, title), "version_id": version_id, "chunks": total,
                              "embedded": embedded, "ok": total > 0 and total == embedded})

        probes = []
        for e in entries:
            if not e.get("probe"):
                continue
            vec = embedder.embed([e["probe"]])[0]
            distance = ChunkEmbedding.embedding.cosine_distance(vec)
            rows = s.execute(
                select(Document.title, DocumentChunk.id, DocumentChunk.heading, (1 - distance).label("score"))
                .join(DocumentChunk, DocumentChunk.id == ChunkEmbedding.chunk_id)
                .join(DocumentVersion, DocumentVersion.id == DocumentChunk.document_version_id)
                .join(Document, Document.id == DocumentVersion.document_id)
                .where(DocumentVersion.is_active, ChunkEmbedding.model == embedder.model, ChunkEmbedding.dim == embedder.dim)
                .where(func.coalesce(Document.document_type, "LEARNING_MATERIAL").in_(args.types) if args.types else true())
                .order_by(distance)
                .limit(args.top_k)
            ).all()
            keys = [titles.get(r.title, r.title) for r in rows]
            top = rows[0] if rows else None
            probes.append({
                "key": e["key"], "probe": e["probe"], "hit": e["key"] in keys,
                "rank": keys.index(e["key"]) + 1 if e["key"] in keys else None,
                "top1": {"key": keys[0], "chunk_id": top.id, "heading": top.heading, "score": round(float(top.score), 4)} if top else None,
            })

    hits = sum(p["hit"] for p in probes)
    summary = {
        "embedding_model": embedder.model,
        "embedding_dim": embedder.dim,
        "quality_metric": settings.rag_embedding_backend == "bedrock",  # hash 백엔드 수치는 품질 지표가 아니다
        "active_versions": len(active),
        "integrity_ok": f"{sum(i['ok'] for i in integrity)}/{len(integrity)}",
        "hit_at_k": f"{hits}/{len(probes)}",
        "k": args.top_k,
        "probe_document_types": args.types or "ALL",
    }
    path = _write_report("verify", {"summary": summary, "integrity": integrity, "probes": probes})
    for i in integrity:
        if not i["ok"]:
            print(f"INTEGRITY FAIL {i['key']} version={i['version_id']} embedded={i['embedded']}/{i['chunks']}")
    for p in probes:
        top = p["top1"] or {}
        print(f"{p['key']:<8} {'HIT ' if p['hit'] else 'MISS'} rank={p['rank'] or '-':<3} "
              f"top1={top.get('key', '-')} ({top.get('score', '-')}) {p['probe']}")
    print(json.dumps(summary, ensure_ascii=False), f"\n보고서: {path}")
    ok = all(i["ok"] for i in integrity) and len(integrity) > 0
    return 0 if ok else 1


def cmd_chunks(args: argparse.Namespace, settings: Settings) -> int:
    """활성 버전의 청크를 Markdown 보고서로 내보낸다(분할 결과 눈으로 확인용)."""
    titles = {e["title"]: e["key"] for e in load_manifest(Path(args.manifest))}
    sf = get_session_factory()
    lines: list[str] = []
    stats: list[str] = []
    with sf() as s:
        course_id = repo.get_course_id(s, settings.rag_course_code)
        for doc, active, _ in repo.list_documents(s, course_id):
            key = titles.get(doc.title, "-")
            if args.only and key not in args.only:
                continue
            if args.document_id and doc.id != args.document_id:
                continue
            if active is None:
                stats.append(f"{key:<8} doc={doc.id:<4} (활성 버전 없음)")
                continue
            chunks = repo.list_chunks(s, active.id)
            tokens = [c.token_count or 0 for c in chunks]
            stats.append(
                f"{key:<8} doc={doc.id:<4} v{active.version_no} chunks={len(chunks):<3} "
                f"tokens min={min(tokens, default=0)} avg={sum(tokens) // max(len(tokens), 1)} max={max(tokens, default=0)}"
                f"  {doc.title}"
            )
            lines += [
                f"# [{key}] {doc.title}",
                "",
                f"- document_id={doc.id}, version_id={active.id} (v{active.version_no}), "
                f"type={doc.document_type or 'LEARNING_MATERIAL'}, chunks={len(chunks)}",
                f"- source: {doc.source_url or active.file_name}",
                "",
            ]
            for c in chunks:
                meta = c.metadata_ or {}
                extra = {k: meta[k] for k in ("heading_path", "merged_headings", "page", "part", "parts", "question_no") if meta.get(k) is not None}
                lines += [
                    f"## #{c.chunk_no} {c.heading or ''}  (chunk_id={c.id}, tokens={c.token_count})",
                    "",
                    f"`{json.dumps(extra, ensure_ascii=False)}`",
                    "",
                    "```text",
                    c.content,
                    "```",
                    "",
                ]
    REPORT_DIR.mkdir(exist_ok=True)
    path = REPORT_DIR / f"chunks-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(stats))
    print(f"보고서: {path}")
    return 0


def cmd_build_content(args: argparse.Namespace, settings: Settings) -> int:
    """강의 본문 Markdown을 적재용 HTML·manifest·목차로 만든다. DB에 접근하지 않는다."""
    from app.domains.rag.pipeline.course_content import ContentError, build_course

    try:
        entries = build_course(Path(args.source), Path(args.out))
    except ContentError as exc:
        print(f"CONTENT_INVALID: {exc}")
        return 1
    for e in entries:
        print(f"{e['key']:<14} {e['file']}")
    print(f"{len(entries)}개 섹션 → {args.out}")
    print(f"적재: python -m app.domains.rag.cli ingest --manifest {Path(args.out) / 'manifest.jsonl'} --input-dir {args.out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    # app/db/session.py는 os.environ의 DATABASE_URL만 읽는다. 로컬 실행 편의를 위해 .env를 환경 변수로 올린다.
    # 이미 설정된 환경 변수(배포 환경 주입값)는 덮어쓰지 않으며, .env가 없으면 아무 일도 하지 않는다.
    load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser(prog="python -m app.domains.rag.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("seed-dev", help="로컬 전용 커리큘럼과 개발용 사용자 생성")
    p = sub.add_parser("ingest", help="manifest 문서를 수집·업로드·처리")
    p.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    p.add_argument("--input-dir", default=str(DEFAULT_INPUT))
    p.add_argument("--only", nargs="*")
    p.add_argument("--actor", default=DEV_ADMIN_EMAIL, help="created_by로 기록할 ADMIN 이메일")
    p.add_argument("--accept-changed", action="store_true", help="sha256이 manifest와 다른 PDF도 등록")
    p = sub.add_parser("reprocess")
    p.add_argument("--version-id", type=int, required=True)
    p.add_argument("--actor", default=DEV_ADMIN_EMAIL)
    p = sub.add_parser("verify", help="적재 결과 검증: 벡터 무결성과 manifest probe Hit@K")
    p.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    p.add_argument("--top-k", type=int, default=5)
    p.add_argument(
        "--types", nargs="*", default=["LEARNING_MATERIAL"],
        help="probe 조회 대상 document_type. probe는 학습 자료 질문이라 기본은 LEARNING_MATERIAL. 인자 없이 주면 전체",
    )
    p = sub.add_parser("chunks", help="활성 chunk를 reports/chunks-*.md로 내보내기")
    p.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    p.add_argument("--only", nargs="*", help="manifest key 목록")
    p.add_argument("--document-id", type=int)
    p = sub.add_parser("build-content", help="content/ 강의 본문을 적재용 HTML과 manifest로 변환")
    p.add_argument("--source", default=str(DEFAULT_CONTENT))
    p.add_argument("--out", default=str(DEFAULT_CONTENT_OUT))
    args = parser.parse_args(argv)
    settings = get_settings()
    handlers = {"seed-dev": cmd_seed_dev, "ingest": cmd_ingest, "reprocess": cmd_reprocess, "verify": cmd_verify, "chunks": cmd_chunks,
                "build-content": cmd_build_content}
    return handlers[args.cmd](args, settings)


if __name__ == "__main__":
    sys.exit(main())
