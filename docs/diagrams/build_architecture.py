"""서비스 아키텍처 (최종) draw.io 그림 만들기 (06_서비스_아키텍처_최종.md 와 같은 내용). 페이지 2장:
  1. 학기 중 구현 아키텍처 (개발 · 시연)
  2. 목표 운영 아키텍처 (3년차, B2G)

  python3 docs/diagrams/build_architecture.py   → docs/diagrams/architecture-final.drawio
  PNG: draw.io -x -f png -s 1 -b 10 -p 1 -o architecture-final.png architecture-final.drawio  (-p 2 → architecture-target-final.png)
draw.io 에서 열어 손으로 고쳐도 됨 (다시 만들면 손으로 고친 것은 덮어씀).
그리는 순서: 배경 상자 → 선 → 아이콘 (아이콘 글자가 선 위에 오도록, 글자 뒤에 배경색).
"""
from pathlib import Path
from xml.sax.saxutils import escape

OUT = Path(__file__).with_name('architecture-final.drawio')
BG, FG, MUTED, RED = '#121212', '#FFFFFF', '#AAB7B8', '#FF4D4D'
SUBNET = '#161E0C'  # Public subnet 배경
AI_BG = '#0B2A27'

layers = {'back': [], 'edge': [], 'front': []}
pages: list[tuple[str, str, int, int, dict]] = []
_n = 0


def new_page(pid: str, name: str, width: int, height: int) -> None:
    global layers
    layers = {'back': [], 'edge': [], 'front': []}
    pages.append((pid, name, width, height, layers))


def nid() -> str:
    global _n
    _n += 1
    return f'c{_n}'


def value(label: str) -> str:
    """줄바꿈은 <br> (html=1), 나머지는 XML 이스케이프"""
    return escape(label.replace('\n', '<br>'), {'"': '&quot;'})


def node(label, x, y, w, h, style, layer='front'):
    i = nid()
    layers[layer].append(f'<mxCell id="{i}" value="{value(label)}" style="{style}" vertex="1" parent="1">'
                         f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
    return i


def edge(src, dst, label='', color=FG, dashed=False, exit=None, entry=None, points=(), bg=BG):
    i = nid()
    width = 2.5 if color == RED else 1.5
    style = (f'edgeStyle=orthogonalEdgeStyle;rounded=0;html=1;strokeColor={color};strokeWidth={width};'
             f'fontColor={FG};fontSize=11;fontStyle=1;labelBackgroundColor={bg};endArrow=classic;endSize=6;')
    if dashed:
        style += 'dashed=1;dashPattern=4 3;'
    if exit:
        style += f'exitX={exit[0]};exitY={exit[1]};exitDx=0;exitDy=0;'
    if entry:
        style += f'entryX={entry[0]};entryY={entry[1]};entryDx=0;entryDy=0;'
    pts = ''.join(f'<mxPoint x="{px}" y="{py}"/>' for px, py in points)
    arr = f'<Array as="points">{pts}</Array>' if pts else ''
    layers['edge'].append(f'<mxCell id="{i}" value="{value(label)}" style="{style}" edge="1" parent="1" source="{src}" target="{dst}">'
                          f'<mxGeometry relative="1" as="geometry">{arr}</mxGeometry></mxCell>')
    return i


def label_style(bg, pos='bottom'):
    where = {'bottom': 'verticalLabelPosition=bottom;verticalAlign=top;labelPosition=center;align=center;',
             'right': 'verticalLabelPosition=middle;verticalAlign=middle;labelPosition=right;align=left;spacingLeft=6;',
             'left': 'verticalLabelPosition=middle;verticalAlign=middle;labelPosition=left;align=right;spacingRight=6;'}[pos]
    return f'{where}whiteSpace=nowrap;html=1;fontColor={FG};fontSize=12;fontStyle=1;labelBackgroundColor={bg};'


def icon(label, x, y, res, fill, grad, size=64, bg=BG, pos='bottom'):
    return node(label, x, y, size, size,
                f'sketch=0;outlineConnect=0;gradientColor={grad};gradientDirection=north;fillColor={fill};strokeColor=#ffffff;'
                f'dashed=0;aspect=fixed;shape=mxgraph.aws4.resourceIcon;resIcon=mxgraph.aws4.{res};' + label_style(bg, pos))


def container(label, x, y, pos='bottom', bg=SUBNET):
    return node(label, x, y, 64, 44, 'sketch=0;outlineConnect=0;fillColor=#ED7100;strokeColor=none;dashed=0;aspect=fixed;'
                                     'pointerEvents=1;shape=mxgraph.aws4.container_1;' + label_style(bg, pos))


def database(label, x, y, color, bg=SUBNET):
    return node(label, x, y, 56, 64, f'shape=cylinder3;boundedLbl=1;backgroundOutline=1;size=10;fillColor={color};strokeColor=#ffffff;'
                                     + label_style(bg))


def group(label, x, y, w, h, gr_icon, stroke, fill='none', font=MUTED, dashed=False):
    return node(label, x, y, w, h,
                'outlineConnect=0;gradientColor=none;html=1;whiteSpace=wrap;fontSize=12;fontStyle=0;container=0;pointerEvents=0;'
                f'collapsible=0;recursiveResize=0;shape=mxgraph.aws4.group;grIcon=mxgraph.aws4.{gr_icon};strokeColor={stroke};'
                f'fillColor={fill};verticalAlign=top;align=left;spacingLeft=30;fontColor={font};{"dashed=1;" if dashed else "dashed=0;"}',
                layer='back')


def box(label, x, y, w, h, stroke=MUTED, fill='#1A1A1A', dashed=False, size=12, layer='front'):
    return node(label, x, y, w, h,
                f'rounded=1;arcSize=6;whiteSpace=wrap;html=1;fillColor={fill};strokeColor={stroke};fontColor={FG};fontSize={size};'
                f'fontStyle=1;align=center;verticalAlign=middle;spacing=6;{"dashed=1;" if dashed else ""}', layer=layer)


def text(label, x, y, w, h, size=12, color=FG, bold=False, align='left', bg=None):
    return node(label, x, y, w, h, f'text;html=1;strokeColor=none;fillColor=none;align={align};verticalAlign=middle;whiteSpace=wrap;'
                                   f'fontColor={color};fontSize={size};fontStyle={1 if bold else 0};'
                                   + (f'labelBackgroundColor={bg};' if bg else ''))


def person(label, x, y):
    return node(label, x, y, 40, 56, f'shape=actor;fillColor=none;strokeColor={FG};strokeWidth=2;' + label_style(BG))


def server(label, x, y):
    return node(label, x, y, 45, 78, 'shape=mxgraph.aws4.traditional_server;fillColor=#FFFFFF;strokeColor=none;aspect=fixed;'
                                     + label_style('#2A1414'))


new_page('impl-final', '서비스 아키텍처 (최종) - 구현', 2220, 1280)
PRIV = '#0C1824'  # Private subnet 배경

# ---------- 제목 ----------
text('서비스 아키텍처 (최종) — 학기 중 구현 · 운영 중', 610, 6, 1000, 28, size=18, bold=True, align='center')
text('2026-12-16 · 앱 서버 c7g.large · 도메인 gunggeum.kr + CloudFront 2개 · 자막 번역 GPT-6 Luna (실패 시 Translate) · Public subnet 2개', 510, 32, 1200, 20,
     size=11, color=MUTED, align='center')

# ---------- 바깥 그룹 ----------
group('AWS Cloud', 300, 60, 1880, 1110, 'group_aws_cloud', MUTED)
group('Asia Pacific (Seoul) ap-northeast-2', 340, 100, 1820, 1040, 'group_region', '#00A4A6', font='#00A4A6', dashed=True)
group('VPC', 680, 140, 1080, 780, 'group_vpc2', '#8C4FFF')
for x, w, name in ((700, 600, 'Availability Zone A'), (1320, 420, 'Availability Zone C')):
    node(name, x, 175, w, 730, f'fillColor=none;strokeColor={MUTED};dashed=1;dashPattern=1 4;verticalAlign=top;align=left;'
                               f'spacingLeft=10;spacingTop=4;fontColor={FG};fontSize=12;html=1;', layer='back')
group('Public subnet A (NAT 전용 · 서버 없음)', 720, 210, 560, 110, 'group_security_group', '#7AA116', fill=SUBNET, font='#7AA116')
group('Private subnet A (인터넷에서 직접 접근 불가)', 720, 340, 560, 545, 'group_security_group', '#147EBA', fill=PRIV, font='#5DADE2')
group('Public subnet C (예비 · 비어 있음)', 1340, 210, 380, 110, 'group_security_group', '#7AA116', fill=SUBNET, font='#7AA116')
group('Private subnet C', 1340, 340, 380, 545, 'group_security_group', '#147EBA', fill=PRIV, font='#5DADE2')
ec2 = group('EC2 c7g.large (Docker Compose · 컨테이너 5개) · 공인 IP 없음', 740, 375, 520, 455, 'group_ec2_instance_contents',
            '#D86613', font='#D86613')
ec2c = group('EC2 t4g.micro (대기 DB 전용)', 1370, 600, 320, 230, 'group_ec2_instance_contents', '#D86613', font='#D86613')
box('', 1800, 140, 340, 640, stroke='#0F5047', fill=AI_BG, layer='back')
box('', 1800, 800, 340, 140, layer='back')
box('', 1800, 960, 340, 160, layer='back')

# ---------- 사용자 · 개발 ----------
phone = node('관광객\n(QR 모바일 웹 · PWA)', 40, 150, 46, 78,
             'shape=mxgraph.aws4.mobile_client;fillColor=#FFFFFF;strokeColor=none;aspect=fixed;' + label_style(BG))
guide = person('해설사\n음성(PCM) · 위치 · 마이크', 43, 350)
oper = person('운영자\n일정 · 공지 입력', 43, 560)
gpu = box('외부 GPU (Colab · Kaggle · 학교)\n인식 모델 학습 · TTS 합성', 10, 760, 250, 56)
gh = box('GitHub', 40, 970, 90, 44)
gha = box('GitHub Actions\n테스트 · 빌드 · 배포', 160, 962, 130, 60)
heritage = box('국가유산청 OpenAPI', 620, 1200, 200, 44)

# ---------- 엣지 서비스 ----------
cf = icon('CloudFront ① 앱 화면\ngunggeum.kr', 430, 180, 'cloudfront', '#5A30B5', '#945DF2')
cf2 = icon('CloudFront ② API\n/api · /ws', 430, 330, 'cloudfront', '#5A30B5', '#945DF2')
s3 = icon('S3\nPWA · servermap · visit\nphotos · DB 백업', 430, 560, 's3', '#277116', '#60A337')
igw = node('Internet Gateway', 652, 245, 56, 56, 'sketch=0;outlineConnect=0;fillColor=#8C4FFF;strokeColor=none;dashed=0;aspect=fixed;'
                                                 'pointerEvents=1;shape=mxgraph.aws4.internet_gateway;' + label_style(BG))
nat = node('NAT 인스턴스 (t4g.nano)\n서버 → 외부 API 호출 통로\n나가는 연결만 허용', 760, 237, 56, 56,
           'sketch=0;outlineConnect=0;fillColor=#8C4FFF;strokeColor=none;dashed=0;aspect=fixed;pointerEvents=1;'
           'shape=mxgraph.aws4.nat_gateway;' + label_style(SUBNET, 'right'))
text('VPC 오리진\n(사설 연결, 추가 요금 없음)', 470, 290, 150, 36, size=11, color='#C9B6FF', bold=True, align='right')

# ---------- EC2 안 ----------
nginx = container('Nginx\n라우팅 · 속도 제한 · 연결 8,192', 978, 400, pos='right', bg=PRIV)
api = container('api (FastAPI · REST)\nask · card · course\nsessions · tours · notices · stats', 880, 530, bg=PRIV)
rt = container('realtime (FastAPI · WS)\n해설사·관람객 소켓\nLuna 교정·번역 · 카드 링크', 1120, 530, bg=PRIV)
pg = database('PostgreSQL + pgvector (기본 DB)\ndocs(콘텐츠 585)\n운영 테이블 7', 884, 690, '#336791', bg=PRIV)
rd = database('Redis\n세션 상태\n자막 Pub/Sub', 1124, 690, '#C6302B', bg=PRIV)
text('보안 그룹: CloudFront 에서 오는 80번만 허용 · SSH 닫음 (SSM 사용)', 875, 833, 520, 16, size=10, color='#5DADE2')

# ---------- 대기 DB ----------
pg2 = database('PostgreSQL 대기 DB\n(실시간 복제 · 읽기 전용)\n기본 DB 장애 시 승격', 1502, 660, '#336791', bg=PRIV)
text('보안 그룹: 앱 서버에서 오는 5432번만 허용', 1360, 395, 340, 30, size=10, color='#5DADE2', align='center')

# ---------- AI · 외부 API ----------
text('AI · 외부 API', 1812, 146, 200, 20, size=12, bold=True)
text('VPC 밖 호출은 모두 NAT 인스턴스 경유', 1812, 166, 300, 18, size=10, color=MUTED)
openai = box('OpenAI GPT-6 Luna\n질의응답 · 코스 LLM\n자막 교정 · 번역 (EN · TH)', 1870, 190, 200, 70, stroke=FG, fill='#1F1F1F', size=11)
bedrock = icon('Bedrock Titan\n임베딩 (1024차원)', 1938, 290, 'bedrock', '#055F4E', '#01A88D', bg=AI_BG)
translate = icon('Translate\n대체 번역 (Luna 실패 시)', 1938, 440, 'translate', '#055F4E', '#01A88D', bg=AI_BG)
transcribe = icon('Transcribe\nSTT 스트리밍 (ko-KR)\n위치별 사용자 지정 어휘', 1938, 600, 'transcribe', '#055F4E', '#01A88D', bg=AI_BG)

# ---------- 범례 ----------
text('범례', 1812, 806, 100, 18, size=12, bold=True)
for k, (lab, col, dash) in enumerate([('실시간 통역 경로 (해설사 음성 → 자막)', RED, False),
                                       ('요청 · 응답', FG, False),
                                       ('백업 · 복제 · 배치 · 관리', MUTED, True)]):
    y = 840 + k * 32
    a = node('', 1820, y, 1, 1, 'text;strokeColor=none;fillColor=none;')
    b = node('', 1880, y, 1, 1, 'text;strokeColor=none;fillColor=none;')
    edge(a, b, color=col, dashed=dash)
    text(lab, 1892, y - 11, 240, 22, size=11)

# ---------- 운영 · 안전장치 ----------
text('운영 · 안전장치', 1812, 966, 200, 20, size=12, bold=True)
icon('CloudWatch\n로그 · 알람 12개', 1830, 995, 'cloudwatch_2', '#B0084D', '#FF4F8B', size=56, bg='#1A1A1A')
icon('AWS Budgets\n$40 알림', 1942, 995, 'cost_explorer', '#3F8624', '#60A337', size=56, bg='#1A1A1A')
icon('IAM\n팀원별 계정 · MFA', 2054, 995, 'identity_and_access_management', '#BE0917', '#F54749', size=56, bg='#1A1A1A')

# ---------- 연결 ----------
# 들어오는 길: 관광객 · 해설사 → CloudFront → (VPC 오리진) → Nginx
edge(phone, cf, 'HTTPS', exit=(1, 0.3), entry=(0, 0.3))
edge(phone, cf2, 'API', exit=(1, 0.8), entry=(0, 0.3), points=[(340, 212), (340, 349)])
edge(guide, cf2, '음성 · 위치 (WSS)', color=RED, exit=(1, 0.3), entry=(0, 0.7))
text('정적 파일', 330, 470, 60, 16, size=11, bold=True)
edge(cf, s3, '', exit=(0, 0.5), entry=(0, 0.5), points=[(400, 212), (400, 592)])
edge(cf2, nginx, '', color=RED, exit=(1, 0.5), entry=(0, 0.5), points=[(625, 362), (625, 422)])
# 나가는 길: EC2 → NAT → IGW
edge(ec2, nat, '', color='#C9B6FF', exit=(0.092, 0), entry=(0.5, 1), bg=PRIV)
edge(nat, igw, '', color='#C9B6FF', exit=(0, 0.5), entry=(1, 0.5))
# Nginx → 컨테이너
edge(nginx, api, '/api/*', exit=(0.25, 1), entry=(0.5, 0), points=[(994, 490), (912, 490)], bg=PRIV)
edge(nginx, rt, '/ws/*', color=RED, exit=(0.75, 1), entry=(0.5, 0), points=[(1026, 490), (1152, 490)], bg=PRIV)
# api
edge(api, pg, '', exit=(0.5, 1), entry=(0.5, 0))
edge(api, rd, '세션', exit=(1, 0.75), entry=(0, 0.3), points=[(1045, 563), (1045, 709)], bg=PRIV)
edge(api, openai, 'LLM · 임베딩', exit=(0, 0.25), entry=(0, 0.5), points=[(850, 541), (850, 330), (1780, 330), (1780, 225)], bg=PRIV)
edge(api, bedrock, '', exit=(0, 0.25), entry=(0, 0.5), points=[(850, 541), (850, 330), (1780, 330), (1780, 322)])
# realtime (빨간 경로)
edge(rt, rd, '', color=RED, exit=(0.5, 1), entry=(0.5, 0), bg=PRIV)
text('Pub/Sub', 1160, 655, 60, 16, size=11, bold=True)
edge(rt, openai, '자막 교정 · 번역', color=RED, exit=(1, 0.1), entry=(0, 0.85), points=[(1760, 534), (1760, 250)], bg=PRIV)
edge(rt, translate, '대체', color=RED, dashed=True, exit=(1, 0.35), entry=(0, 0.5), points=[(1790, 545), (1790, 472)], bg=PRIV)
edge(rt, transcribe, 'STT 스트리밍 (PCM 조각)', color=RED, exit=(1, 0.98), entry=(0, 0.5), points=[(1770, 573), (1770, 632)], bg=PRIV)
# DB 2개: 실시간 복제 + 매일 백업
edge(pg, pg2, '실시간 복제 (스트리밍 복제 · WAL)', color='#5DADE2', dashed=True, exit=(0, 0.9), entry=(0, 0.5),
     points=[(860, 748), (860, 865), (1450, 865), (1450, 692)], bg=PRIV)
edge(pg, s3, '매일 pg_dump (S3 게이트웨이 엔드포인트)', color=MUTED, dashed=True, exit=(0, 0.3), entry=(1, 0.5),
     points=[(560, 709), (560, 592)])
# 배치 · 관리 · 배포
edge(gpu, s3, '모델 · 오디오 업로드', color=MUTED, dashed=True, exit=(1, 0.5), entry=(0.5, 1), points=[(462, 788)])
edge(oper, ec2, 'SSM 세션 관리자 · python -m app.cli', exit=(1, 0.5), entry=(0, 0.71), points=[(330, 588), (330, 698)])
edge(gh, gha, '', exit=(1, 0.5), entry=(0, 0.5))
edge(gha, s3, 'PWA 빌드', color=MUTED, dashed=True, exit=(0.5, 0), entry=(0.75, 1), points=[(225, 900), (478, 900)])
edge(gha, ec2, 'SSM 배포 (docker compose)', color=MUTED, dashed=True, exit=(1, 0.5), entry=(0, 0.95), points=[(710, 992), (710, 807)])
edge(heritage, ec2, '문서 적재 (AI 배치 → docs.sql.gz)', color=MUTED, dashed=True, exit=(0.7, 0), entry=(0.0385, 1))

# =====================================================================
# 2. 목표 운영 아키텍처 (3년차 · B2G)
# =====================================================================
new_page('target-final', '서비스 아키텍처 (최종) - 목표 운영', 2260, 1260)
APP_BG, DATA_BG = '#0C1A2A', '#1A0F24'

text('서비스 아키텍처 (최종) — 목표 운영 (3년차 · B2G 위탁 운영)', 700, 6, 860, 28, size=18, bold=True, align='center')
text('구현 아키텍처와 같은 컨테이너 이미지를 관리형 서비스로 옮긴 구성 · STT = Amazon Transcribe (2026-10-27)', 700, 32, 860, 20, size=11,
     color=MUTED, align='center')

# 그룹
group('AWS Cloud', 290, 60, 1700, 1180, 'group_aws_cloud', MUTED)
group('Asia Pacific (Seoul) ap-northeast-2', 600, 90, 1370, 1130, 'group_region', '#00A4A6', font='#00A4A6', dashed=True)
group('VPC', 620, 130, 890, 880, 'group_vpc2', '#8C4FFF')
for x, name in ((700, 'Availability Zone A'), (1110, 'Availability Zone C')):
    node(name, x, 165, 380, 830, f'fillColor=none;strokeColor={MUTED};dashed=1;dashPattern=1 4;verticalAlign=top;align=left;'
                                 f'spacingLeft=10;spacingTop=4;fontColor={FG};fontSize=12;html=1;', layer='back')
    group('Public subnet', x + 15, 200, 350, 145, 'group_security_group', '#7AA116', fill=SUBNET, font='#7AA116')
    group('Private subnet · App', x + 15, 365, 350, 345, 'group_security_group', '#00A4A6', fill=APP_BG, font='#00A4A6')
    group('Private subnet · Data', x + 15, 730, 350, 245, 'group_security_group', '#C925D1', fill=DATA_BG, font='#C925D1')
box('', 1530, 130, 420, 640, stroke='#0F5047', fill=AI_BG, layer='back')
box('', 1530, 790, 420, 180, stroke=MUTED, layer='back')
box('', 820, 1040, 690, 170, layer='back')
box('', 1530, 1000, 420, 150, layer='back')

# 사용자 · 개발
phone2 = node('관광객\n(QR 모바일 웹 · PWA)', 40, 150, 46, 78,
              'shape=mxgraph.aws4.mobile_client;fillColor=#FFFFFF;strokeColor=none;aspect=fixed;' + label_style(BG))
guide2 = person('해설사 (구독 가이드)\n음성(PCM) · 위치 · 마이크', 43, 360)
oper2 = person('운영기관 · 운영자\n일정 · 공지 · 리포트', 43, 560)
gh2 = box('GitHub', 30, 1080, 90, 44)
gha2 = box('GitHub Actions\n테스트 · 이미지 빌드', 150, 1072, 130, 60)

# 전역 서비스 (리전 밖)
r53 = icon('Route 53\n도메인', 330, 140, 'route_53', '#4D27A8', '#A166FF', size=56)
cf2 = icon('CloudFront\nHTTPS', 460, 140, 'cloudfront', '#5A30B5', '#945DF2')
acm = icon('ACM\n인증서', 330, 300, 'certificate_manager_3', '#BE0917', '#F54749', size=56)
waf = icon('WAF\n요청 제한 (LLM · 세션 생성)', 460, 300, 'waf', '#BE0917', '#F54749')
s3b = icon('S3\nPWA · 지도 · 판정 데이터\n사진 · 모델 · 해설 오디오', 460, 480, 's3', '#277116', '#60A337')

# VPC 입구
igw2 = node('Internet Gateway', 632, 197, 56, 56, 'sketch=0;outlineConnect=0;fillColor=#8C4FFF;strokeColor=none;dashed=0;aspect=fixed;'
                                                  'pointerEvents=1;shape=mxgraph.aws4.internet_gateway;' + label_style(BG))
alb = icon('Application Load Balancer\n/api · /ws (WebSocket)', 1063, 193, 'elastic_load_balancing', '#4D27A8', '#A166FF', bg=SUBNET)
nat_style = ('sketch=0;outlineConnect=0;fillColor=#8C4FFF;strokeColor=none;dashed=0;aspect=fixed;pointerEvents=1;'
             'shape=mxgraph.aws4.nat_gateway;' + label_style(SUBNET))
node('NAT Gateway', 760, 262, 52, 52, nat_style)
node('NAT Gateway', 1390, 262, 52, 52, nat_style)


def fargate(label, x, y):
    return icon(label, x, y, 'fargate', '#D45B07', '#F78E04', size=56, bg=APP_BG)


apis, rts = [], []
for x0 in (700, 1110):
    apis.append(fargate('API 서비스\nFargate', x0 + 70, 420))
    rts.append(fargate('실시간 통역\nFargate', x0 + 230, 420))
text('ECS Auto Scaling · API = 관광객 수 · 실시간 통역 = 동시 세션 수', 735, 560, 720, 20, size=11, color='#7FD6D6',
     align='center', bg=APP_BG)
text('두 AZ 모두 같은 연결 (그림은 AZ C 만 바깥 서비스와 연결)', 735, 590, 720, 20, size=11, color=MUTED, align='center', bg=APP_BG)

rds_a = icon('RDS PostgreSQL\n(PostGIS · pgvector)', 760, 790, 'rds', '#2E27AD', '#527FFF', size=56, bg=DATA_BG)
ec_a = icon('ElastiCache (Redis)\nPub/Sub · 세션', 930, 790, 'elasticache', '#2E27AD', '#527FFF', size=56, bg=DATA_BG)
rds_c = icon('RDS Standby', 1170, 790, 'rds', '#2E27AD', '#527FFF', size=56, bg=DATA_BG)
ec_c = icon('ElastiCache Replica', 1340, 790, 'elasticache', '#2E27AD', '#527FFF', size=56, bg=DATA_BG)

# AI · 외부 API
text('AI · 외부 API (VPC 밖 호출은 AZ별 NAT 경유)', 1542, 136, 400, 20, size=12, bold=True)
openai2 = box('OpenAI GPT-6 Luna\n질의응답 · 코스 · 자막 번역\n키는 Secrets Manager', 1620, 170, 240, 70, stroke=FG, fill='#1F1F1F', size=11)
bedrock2 = icon('Bedrock Titan\n임베딩', 1708, 285, 'bedrock', '#055F4E', '#01A88D', bg=AI_BG)
translate2 = icon('Translate\n대체 번역 · 공지 번역', 1708, 435, 'translate', '#055F4E', '#01A88D', bg=AI_BG)
transcribe2 = icon('Transcribe\nSTT 스트리밍 · 1초 단위 과금\n(위치별 어휘 + 후처리 사전)', 1708, 600, 'transcribe', '#055F4E', '#01A88D', bg=AI_BG)

# 데이터 수집
text('데이터 수집 (서버리스)', 1542, 796, 300, 20, size=12, bold=True)
eb = icon('EventBridge\n공지 10분 · 문서 주 1회', 1580, 840, 'eventbridge', '#B0084D', '#FF4F8B', size=56, bg='#1A1A1A')
lam = icon('Lambda\n수집 · 번역 · 적재', 1790, 840, 'lambda', '#D45B07', '#F78E04', size=56, bg='#1A1A1A')
heritage2 = box('국가유산청 OpenAPI\n궁 공지', 2030, 846, 200, 54)

# 리전 안 · VPC 밖
gpu2 = icon('EC2 GPU (필요할 때만)\n모델 재학습 · TTS 합성', 660, 1080, 'ec2', '#D45B07', '#F78E04', size=56)

# 운영
text('운영 · 보안', 832, 1046, 200, 20, size=12, bold=True)
icon('CloudWatch\n로그 · 알람 12개', 870, 1080, 'cloudwatch_2', '#B0084D', '#FF4F8B', size=56, bg='#1A1A1A')
icon('Secrets Manager\nOpenAI 키 · DB · 가이드 코드', 1030, 1080, 'secrets_manager', '#BE0917', '#F54749', size=56, bg='#1A1A1A')
ecr = icon('ECR\n컨테이너 이미지', 1210, 1080, 'ecr', '#D45B07', '#F78E04', size=56, bg='#1A1A1A')
icon('AWS Budgets\n비용 알림', 1380, 1080, 'cost_explorer', '#3F8624', '#60A337', size=56, bg='#1A1A1A')

# 범례
text('범례', 1542, 1006, 100, 18, size=12, bold=True)
for k, (lab, col, dash) in enumerate([('실시간 통역 경로 (해설사 음성 → 자막)', RED, False),
                                       ('요청 · 응답', FG, False),
                                       ('복제 · 배치 · 대안 경로', MUTED, True)]):
    y = 1040 + k * 32
    a = node('', 1550, y, 1, 1, 'text;strokeColor=none;fillColor=none;')
    b = node('', 1610, y, 1, 1, 'text;strokeColor=none;fillColor=none;')
    edge(a, b, color=col, dashed=dash)
    text(lab, 1622, y - 11, 300, 22, size=11)

# 연결 — 입구
edge(phone2, cf2, 'HTTPS', exit=(1, 0.3), entry=(0, 0.3))
edge(guide2, cf2, '발화 · 위치 (WSS)', color=RED, exit=(1, 0.3), entry=(0, 0.75), points=[(270, 377), (270, 188)])
edge(oper2, cf2, '운영 도구 (HTTPS)', exit=(1, 0.5), entry=(0, 0.9), points=[(290, 588), (290, 198)])
edge(r53, cf2, '', color=MUTED, dashed=True, exit=(1, 0.5), entry=(0, 0.5))
edge(acm, cf2, '', color=MUTED, dashed=True, exit=(0.5, 0), entry=(0.25, 1), points=[(358, 260), (476, 260)])
edge(waf, cf2, '', color=MUTED, dashed=True, exit=(0.5, 0), entry=(0.5, 1))
edge(cf2, s3b, '정적 파일', exit=(0, 0.6), entry=(0, 0.5), points=[(420, 178), (420, 512)])
edge(cf2, igw2, '/api · /ws', exit=(1, 0.5), entry=(0, 0.5), points=[(590, 172), (590, 225)])
edge(igw2, alb, '', exit=(1, 0.5), entry=(0, 0.5), bg=SUBNET)
# ALB → 서비스
for a_, r_ in zip(apis, rts):
    edge(alb, a_, '', exit=(0.5, 1), entry=(0.5, 0), bg=APP_BG)
    edge(alb, r_, '', color=RED, exit=(0.5, 1), entry=(0.5, 0), bg=APP_BG)
# AZ 안
edge(rts[0], ec_a, 'Pub/Sub', color=RED, exit=(0.5, 1), entry=(0.5, 0), bg=APP_BG)
edge(rts[1], ec_a, '', color=RED, exit=(0.5, 1), entry=(1, 0.5), points=[(1368, 724), (1080, 724), (1080, 818)])
edge(apis[0], rds_a, '', exit=(0.5, 1), entry=(0.5, 0), bg=APP_BG)
edge(apis[1], rds_a, '', exit=(0.5, 1), entry=(1, 0.25), points=[(1208, 716), (900, 716), (900, 804)])
edge(rds_a, rds_c, '동기 복제 (Multi-AZ)', color=MUTED, dashed=True, exit=(1, 0.75), entry=(0, 0.75), points=[(840, 832), (840, 900), (1150, 900), (1150, 832)], bg=DATA_BG)
edge(ec_a, ec_c, '복제', color=MUTED, dashed=True, exit=(1, 0.9), entry=(0, 0.9), points=[(1010, 840), (1010, 940), (1320, 940), (1320, 840)], bg=DATA_BG)
# AZ C → 바깥 서비스
edge(apis[1], openai2, 'LLM · 임베딩', exit=(0.25, 0), entry=(0, 0.5), points=[(1194, 395), (1515, 395), (1515, 205)])
edge(apis[1], bedrock2, '', exit=(0.25, 0), entry=(0, 0.5), points=[(1194, 395), (1515, 395), (1515, 317)])
edge(rts[1], translate2, '번역', color=RED, exit=(1, 0.3), entry=(0, 0.5), points=[(1525, 437), (1525, 467)], bg=AI_BG)
edge(rts[1], transcribe2, 'STT 스트리밍 (PCM)', color=RED, exit=(0.75, 1), entry=(0, 0.5), points=[(1382, 632)], bg=AI_BG)
# 수집 · 학습 · 배포
edge(eb, lam, '', exit=(1, 0.5), entry=(0, 0.5))
edge(lam, heritage2, '', color=MUTED, dashed=True, exit=(1, 0.5), entry=(0, 0.5))
edge(lam, rds_a, '적재', color=MUTED, dashed=True, exit=(0.5, 1), entry=(0.5, 1), points=[(1818, 990), (788, 990)])
edge(gpu2, s3b, '모델 · TTS 업로드', color=MUTED, dashed=True, exit=(0, 0.5), entry=(0.5, 1), points=[(492, 1108)])
edge(gh2, gha2, '', exit=(1, 0.5), entry=(0, 0.5))
edge(gha2, ecr, '이미지 push', color=MUTED, dashed=True, exit=(1, 0.75), entry=(0.5, 1), points=[(560, 1117), (560, 1225), (1238, 1225)])
edge(gha2, s3b, 'PWA', color=MUTED, dashed=True, exit=(0.5, 0), entry=(0, 0.85), points=[(215, 1000), (400, 1000), (400, 534)])

diagrams = ''.join(
    f'<diagram id="{pid}" name="{name}"><mxGraphModel dx="{w}" dy="{h}" grid="1" gridSize="10" guides="1" tooltips="1" connect="1" '
    f'arrows="1" fold="1" page="1" pageScale="1" pageWidth="{w}" pageHeight="{h}" background="{BG}" math="0" shadow="0"><root>'
    '<mxCell id="0"/><mxCell id="1" parent="0"/>' + ''.join(ly['back'] + ly['edge'] + ly['front']) + '</root></mxGraphModel></diagram>'
    for pid, name, w, h, ly in pages)
OUT.write_text(f'<mxfile host="drawio">{diagrams}</mxfile>', encoding='utf-8')
print(OUT)
