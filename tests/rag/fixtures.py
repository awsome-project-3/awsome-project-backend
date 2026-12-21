"""테스트용 소형 합성 문서(네트워크 없음)."""

IAM_HTML = """<!DOCTYPE html><html><head><title>IAM 보안 모범 사례</title></head><body>
<div id="main-col-body">
<awsdocs-language-banner></awsdocs-language-banner>
<awsui-alert class="awsdocs-page-banner">기계 번역으로 제공되는 번역입니다.</awsui-alert>
<h1>IAM의 보안 모범 사례</h1>
<p>AWS 리소스를 보호하려면 IAM 모범 사례를 따르세요.</p>
<div class="highlights"><h6>주제</h6><ul><li>최소 권한 적용</li></ul></div>
<h2>최소 권한 적용</h2>
<p>IAM 정책을 사용하여 권한을 설정하는 경우 작업을 수행하는 데 필요한 권한만 부여합니다. 최소 권한을 부여하려면
IAM Access Analyzer로 액세스 활동 기반 정책을 생성합니다.</p>
<h2>다중 인증(MFA) 필요</h2>
<p>루트 사용자와 IAM 사용자에게 MFA를 요구합니다.</p>
<table><tr><th>유형</th><th>설명</th></tr><tr><td>가상 MFA</td><td>휴대폰 앱</td></tr></table>
<awsdocs-copyright></awsdocs-copyright>
</div></body></html>"""

VPC_HTML = """<!DOCTYPE html><html><head><title>VPC 보안</title></head><body><div id="main-col-body">
<h1>VPC 보안 모범 사례</h1>
<h2>보안 그룹과 네트워크 ACL</h2>
<p>보안 그룹은 인스턴스 수준에서 인바운드와 아웃바운드 트래픽을 제어합니다. 네트워크 ACL은 서브넷 수준에서 트래픽을 보호합니다.</p>
</div></body></html>"""

RDS_HTML = """<!DOCTYPE html><html><head><title>RDS Multi-AZ</title></head><body><div id="main-col-body">
<h1>RDS 다중 AZ DB 인스턴스 배포</h1>
<h2>장애 조치</h2>
<p>기본 DB 인스턴스에 장애가 발생하면 Amazon RDS가 다른 가용 영역의 대기 인스턴스로 자동 장애 조치합니다.</p>
</div></body></html>"""


def long_html(sections: int = 3, paragraphs: int = 30) -> str:
    body = []
    for s in range(sections):
        body.append(f"<h2>절 {s}</h2>")
        for p in range(paragraphs):
            body.append("<p>" + f"절 {s}의 문단 {p}입니다. 고가용성 아키텍처와 확장성에 대한 설명을 충분히 길게 씁니다. " * 3 + "</p>")
    body.append("<h2>표</h2><table><tr><th>열A</th><th>열B</th></tr>")
    body.extend(f"<tr><td>값 {i} 가나다라마바사 아자차카타파하</td><td>설명 {i} 가나다라마바사 아자차카타파하</td></tr>" for i in range(150))
    body.append("</table>")
    return '<html><head><title>긴 문서</title></head><body><div id="main-col-body"><h1>긴 문서</h1>' + "".join(body) + "</div></body></html>"
