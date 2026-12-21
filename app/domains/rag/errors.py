"""콘텐츠/RAG 오류 코드와 사용자 안내 메시지.

응답은 공통 핸들러가 {"code", "message"}로 만든다(architecture.md "오류 정의와 공통 예외 처리").
요청마다 달라지는 사유(버전 번호, 파일 크기 등)는 응답에 넣지 않고 예외 문자열과 로그에만 남긴다.
"""

from enum import unique

from app.core.exceptions import ErrorCode


@unique
class RagErrorCode(ErrorCode):
    # 인증: 공통 인증(get_current_user) 연동 전 임시 코드
    RAG_AUTH_NOT_CONFIGURED = (401, "관리자 인증이 아직 연동되지 않았습니다.")

    # 문서 등록 입력
    RAG_INVALID_DOCUMENT_TYPE = (400, "문서 유형을 확인하세요.")
    RAG_INVALID_SOURCE_TYPE = (400, "출처 유형을 확인하세요.")
    RAG_TITLE_REQUIRED = (400, "문서 제목을 입력하세요.")
    RAG_INVALID_SCOPE = (400, "단원과 섹션을 확인하세요.")
    RAG_INVALID_SOURCE_URL = (400, "출처 주소는 https여야 합니다.")
    RAG_FILE_EMPTY = (400, "빈 파일은 등록할 수 없습니다.")
    RAG_FILE_TOO_LARGE = (413, "파일 크기 제한을 넘었습니다.")
    RAG_DOCUMENT_SCOPE_CONFLICT = (409, "이미 다른 유형이나 범위로 등록된 문서입니다.")
    RAG_INVALID_MANIFEST = (400, "수집 목록(manifest) 항목을 확인하세요.")

    # 조회·처리
    RAG_COURSE_NOT_FOUND = (404, "강의를 찾을 수 없습니다.")
    RAG_VERSION_NOT_FOUND = (404, "문서 버전을 찾을 수 없습니다.")
    RAG_RUN_IN_PROGRESS = (409, "이미 처리 중인 문서 버전입니다.")
    RAG_UPLOAD_FAILED = (502, "원본 파일 저장에 실패했습니다.")
