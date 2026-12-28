"""공개용 API 명세 페이지(site/index.html) 생성.

실행: python tools/api-docs/build.py
FastAPI 코드에서 명세와 권한을 읽으므로 DB나 서버 실행은 필요 없다.
develop에 병합하면 .github/workflows/api-docs.yml이 실행해 GitHub Pages에 공개한다.
"""

import json
import re
import shutil
import sys
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from fastapi.routing import iter_route_contexts  # noqa: E402

from app.api.dependencies import (  # noqa: E402
    get_current_user,
    require_admin,
    require_instructor,
    require_student,
)
from app.main import app  # noqa: E402

SPEC = app.openapi()
SCHEMAS = SPEC["components"]["schemas"]

# 화면에 보여 줄 묶음과 순서. 여기에 없는 새 태그는 '기타'에 표시
GROUPS = [
    ("계정", ["인증"]),
    ("학습", ["학습 진도", "학습하기", "AI 튜터", "AI가 질문하기", "이의신청"]),
    ("모의시험", ["모의시험", "비전 관제"]),
    ("하네스", ["차단 신고", "차단 기록", "하네스 규칙"]),
    ("운영", ["관리자 대시보드", "시스템 상태", "RAG 관리자", "비전 관제(관리자)"]),
]
# 명세의 태그 이름 중 화면에서 바꿔 보여 줄 것
NAMES = {
    "학습 진도": "강의와 진도",
    "학습하기": "강의 본문",
    "AI가 질문하기": "AI 질문",
    "비전 관제": "자리 확인",
    "RAG 관리자": "학습 자료",
    "비전 관제(관리자)": "비전 관제",
}
ROLES = {"public": "공개", "login": "로그인", "student": "수강생", "instructor": "강사", "admin": "관리자"}
STATUS = {
    "200": "성공",
    "201": "생성됨",
    "202": "접수됨",
    "204": "성공",
    "400": "잘못된 요청",
    "401": "로그인 필요",
    "403": "권한 없음",
    "404": "찾을 수 없음",
    "409": "현재 상태와 충돌",
    "413": "파일 크기 초과",
    "422": "입력값 오류",
    "429": "요청 한도 초과",
    "502": "외부 서비스 오류",
    "503": "일시적으로 사용 불가",
}
SAMPLES = {
    "date-time": "2026-12-24T13:20:00+09:00",
    "date": "2026-12-24",
    "email": "student@example.com",
    "uuid": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
    # 형식 정보가 없는 필드는 이름으로 구분
    "nickname": "학습자",
    "role": "STUDENT",
    "token_type": "bearer",
    "access_token": "<JWT>",
    "password": "<비밀번호>",
}


def role_of(route: Any) -> str:
    """라우트에 선언된 실제 의존성에서 필요한 권한을 찾는다."""

    def calls(dependant: Any) -> Iterator[Any]:
        for child in dependant.dependencies:
            yield child.call
            yield from calls(child)

    found = set(calls(route.dependant))
    for call, role in (
        (require_admin, "admin"),
        (require_instructor, "instructor"),
        (require_student, "student"),
        (get_current_user, "login"),
    ):
        if call in found:
            return role
    return "login" if any(getattr(c, "__name__", "") == "get_authenticated_account" for c in found) else "public"


def text(value: str) -> str:
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", escape(value.strip())).replace("\n", "<br>")


def resolve(schema: dict) -> tuple[dict, bool]:
    """$ref와 null 허용을 풀어 (실제 스키마, null 가능 여부) 반환."""
    nullable = False
    while True:
        if "$ref" in schema:
            extra = {k: v for k, v in schema.items() if k != "$ref"}
            schema = SCHEMAS[schema["$ref"].rsplit("/", 1)[1]] | extra
            continue
        options = schema.get("anyOf") or schema.get("oneOf") or schema.get("allOf")
        if not options:
            return schema, nullable
        real = [o for o in options if o.get("type") != "null"]
        nullable = nullable or len(real) < len(options)
        if len(real) != 1:
            return schema, nullable
        schema = real[0] | {k: v for k, v in schema.items() if k not in ("anyOf", "oneOf", "allOf")}


def type_name(schema: dict) -> str:
    schema, _ = resolve(schema)
    if options := schema.get("anyOf") or schema.get("oneOf"):
        return " 또는 ".join(dict.fromkeys(type_name(o) for o in options if o.get("type") != "null"))
    kind = schema.get("type", "object" if "properties" in schema else "any")
    if kind == "array":
        return f"{type_name(schema.get('items', {}))}[]"
    if schema.get("format") == "date-time":
        return "datetime"
    if schema.get("format") == "binary" or "contentMediaType" in schema:
        return "file"
    return {"integer": "int", "boolean": "bool"}.get(kind, kind)


def limits(schema: dict) -> str:
    schema, _ = resolve(schema)
    parts = []
    for low, high, unit in (("minLength", "maxLength", "자"), ("minimum", "maximum", "")):
        a, b = schema.get(low), schema.get(high)
        if a is not None and b is not None:
            parts.append(f"{a}~{b}{unit}")
        elif b is not None:
            parts.append(f"최대 {b}{unit}")
        elif a is not None:
            parts.append(f"{a}{unit} 이상")
    if schema.get("exclusiveMinimum") is not None:
        parts.append(f"{schema['exclusiveMinimum']} 초과")
    if schema.get("default") is not None:
        parts.append(f"기본값 {json.dumps(schema['default'], ensure_ascii=False)}")
    html = f"<span class=limit>{escape(' · '.join(parts))}</span>" if parts else ""
    if values := schema.get("enum"):
        html += "<span class=enum>" + "".join(f"<code>{escape(str(v))}</code>" for v in values) + "</span>"
    return html


def rows(schema: dict, request: bool, depth: int = 0, seen: tuple = ()) -> Iterator[str]:
    """객체의 필드를 한 줄씩 표시. 안쪽 필드는 들여쓰고, 선택 여부는 요청에만 표시."""
    schema, _ = resolve(schema)
    while schema.get("type") == "array":
        schema, _ = resolve(schema.get("items", {}))
    title = schema.get("title")
    if title in seen or depth > 4:
        return
    for name, field in schema.get("properties", {}).items():
        inner, nullable = resolve(field)
        marks = "<em>선택</em>" if request and name not in schema.get("required", []) else ""
        marks += "<em>null 가능</em>" if nullable else ""
        note = field.get("description") or inner.get("description") or ""
        yield (
            f'<tr><td style="--d:{depth}"><code class=field>{escape(name)}</code></td>'
            f"<td><span class=type>{escape(type_name(field))}</span>{marks}</td>"
            f"<td>{text(note)}{limits(field)}</td></tr>"
        )
        yield from rows(field, request, depth + 1, (*seen, title))


def table(body: str, *heads: str) -> str:
    head = "".join(f"<th>{h}</th>" for h in heads)
    return f"<div class=scroll><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"


def sample(schema: dict, seen: tuple = (), name: str = "") -> Any:
    """형식을 보여 주는 예시 값. 실제 데이터가 아니다."""
    schema, _ = resolve(schema)
    if schema.get("examples"):
        return schema["examples"][0]
    for key in ("example", "default"):
        if schema.get(key) is not None:
            return schema[key]
    if schema.get("enum"):
        return schema["enum"][0]
    if options := schema.get("anyOf") or schema.get("oneOf"):
        return sample(options[0], seen)
    kind, title = schema.get("type"), schema.get("title")
    if kind == "array":
        inner = sample(schema.get("items", {}), seen)
        return [] if inner is None else [inner]
    if "properties" in schema:
        if title in seen:
            return None
        return {k: sample(v, (*seen, title), k) for k, v in schema["properties"].items()}
    if kind in ("integer", "number"):
        return max(1, schema.get("minimum", 1))
    if kind == "string":
        return SAMPLES.get(name) or SAMPLES.get(schema.get("format", ""), "문자열")
    return {"boolean": True, "object": {}}.get(kind)


def code(label: str, value: Any) -> str:
    body = escape(json.dumps(value, ensure_ascii=False, indent=2), quote=False)
    body = re.sub(r'^(\s*)("[^"]*")(:)', r"\1<b>\2</b>\3", body, flags=re.M)
    return (
        f"<figure><figcaption>{label}<button type=button class=copy>복사</button></figcaption>"
        f"<pre tabindex=0>{body}</pre></figure>"
    )


def errors(responses: dict) -> str:
    lines = []
    for status in sorted(s for s in responses if s >= "400"):
        note = responses[status].get("description", "")
        media = responses[status].get("content", {}).get("application/json", {})
        found = [(k, v.get("summary", "")) for k, v in media.get("examples", {}).items()]
        if not found and isinstance(media.get("example"), dict) and "code" in media["example"]:
            found = [(media["example"]["code"], media["example"].get("message", ""))]
        if not found:  # "코드 · 메시지 / 코드 · 메시지" 형식의 설명
            found = re.findall(r"([A-Z][A-Z_]{4,}) · ([^/]+)", note)
        if not found:
            found = [("", STATUS.get(status, note) if note in ("", "Validation Error") else note)]
        for index, (name, message) in enumerate(found):
            head = "" if index else f'<td rowspan="{len(found)}"><span class="status bad">{status}</span></td>'
            # 명세에 오류 코드가 없으면 의미만 넓게 표시
            cells = f"<td><code>{escape(name)}</code></td><td>" if name else "<td colspan=2>"
            lines.append(f"<tr>{head}{cells}{text(message)}</td></tr>")
    return "".join(lines)


def endpoint(method: str, path: str, operation: dict, role: str) -> str:
    left, right = [], []
    if parameters := operation.get("parameters"):
        where = {"path": "경로", "query": "쿼리", "header": "헤더", "cookie": "쿠키"}
        body = "".join(
            f"<tr><td><code class=field>{escape(p['name'])}</code></td>"
            f"<td><span class=type>{escape(type_name(p['schema']))}</span><em>{where[p['in']]}</em>"
            f"{'' if p.get('required') else '<em>선택</em>'}</td>"
            f"<td>{text(p.get('description', ''))}{limits(p['schema'])}</td></tr>"
            for p in parameters
        )
        left.append(f"<h4>파라미터</h4>{table(body, '이름', '형식', '설명')}")
    if request := operation.get("requestBody"):
        media, content = next(iter(request["content"].items()))
        label = "요청 본문" + (" <small>파일 업로드 (multipart/form-data)</small>" if "multipart" in media else "")
        left.append(f"<h4>{label}</h4>{table(''.join(rows(content['schema'], True)), '필드', '형식', '설명')}")
        if "json" in media:
            right.append(code("요청 형식 예시", sample(content["schema"])))
    success = min(s for s in operation["responses"] if s < "400")
    schema = operation["responses"][success].get("content", {}).get("application/json", {}).get("schema")
    title = f'<h4>응답 <span class="status ok">{success}</span> <small>{STATUS.get(success, "")}</small></h4>'
    if schema:
        body = "".join(rows(schema, False))
        left.append(title + (table(body, "필드", "형식", "설명") if body else ""))
        right.append(code("응답 형식 예시", sample(schema)))
    else:
        left.append(f"{title}<p class=muted>본문 없음</p>")
    if lines := errors(operation["responses"]):
        left.append(f"<div class=errors><h4>오류</h4>{table(lines, '상태', '코드', '의미')}</div>")

    anchor = f"{method}-{re.sub(r'[^a-z0-9]+', '-', path.lower()).strip('-')}"
    shown = re.sub(r"(\{[^}]+\})", r"<i>\1</i>", escape(path))
    description = operation.get("description", "")
    search = escape(f"{method} {path} {operation['summary']} {description}".lower())
    examples = f"<div class=examples>{''.join(right)}</div>" if right else ""
    return (
        f'<details class=api id="{anchor}" data-role={role} data-search="{search}"><summary>'
        f'<span class="method {method}">{method.upper()}</span><span class=path>{shown}</span>'
        f"<span class=name>{escape(operation['summary'])}</span>"
        f'<span class="role {role}">{ROLES[role]}</span></summary><div class=body>'
        f"{f'<p class=desc>{text(description)}</p>' if description else ''}"
        f'<div class="cols{"" if right else " one"}"><div>{"".join(left)}</div>{examples}</div></div></details>'
    )


def build() -> str:
    # include_router로 묶인 라우트까지 상위 의존성을 합쳐 펼침
    roles = {
        (method.lower(), route.path): role_of(route)
        for route in iter_route_contexts(app.routes)
        if getattr(route, "dependant", None)
        for method in route.methods
    }
    by_tag: dict[str, list[str]] = {}
    for path, methods in SPEC["paths"].items():
        for method, operation in methods.items():
            role = roles[method, path]
            # 권한을 찾지 못한 API를 공개로 잘못 표시하지 않도록 중단
            if (role == "public") == bool(operation.get("security")):
                raise SystemExit(f"권한 확인 필요: {method.upper()} {path}")
            by_tag.setdefault(operation.get("tags", ["분류 없음"])[0], []).append(endpoint(method, path, operation, role))
    known = {tag for _, tags in GROUPS for tag in tags}
    others = [tag for tag in by_tag if tag not in known]
    groups = [(name, [tag for tag in tags if tag in by_tag]) for name, tags in [*GROUPS, ("기타", others)]]

    menu, sections = [], []
    for group, tags in groups:
        if tags:
            menu.append(f"<p>{group}</p>")
        for tag in tags:
            name, items, anchor = NAMES.get(tag, tag), by_tag[tag], f"g{len(sections) + 1}"
            menu.append(f'<a href="#{anchor}">{escape(name)}<span>{len(items)}</span></a>')
            sections.append(f'<section id="{anchor}"><h2>{escape(name)}</h2>{"".join(items)}</section>')
    total = sum(map(len, by_tag.values()))
    page = Path(__file__).with_name("template.html").read_text(encoding="utf-8")
    for key, value in {
        "menu": "".join(menu),
        "sections": "".join(sections),
        "total": str(total),
        "date": datetime.now(timezone(timedelta(hours=9))).date().isoformat(),
    }.items():
        page = page.replace("{{" + key + "}}", value)
    print(f"API {total}개")
    return page


if __name__ == "__main__":
    site = ROOT / "site"
    site.mkdir(exist_ok=True)
    (site / "index.html").write_text(build(), encoding="utf-8", newline="\n")
    shutil.copy(Path(__file__).with_name("logo.png"), site)
