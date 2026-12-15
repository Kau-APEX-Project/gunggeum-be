# gunggeum-be

宮今(궁금) 경복궁 외국인 관광객 안내 서비스의 백엔드입니다. 관광객용 엔드포인트 13개(REST 11 + WebSocket 2), 운영자 API 15개, 그리고 EC2 한 대에서 돌리는 Docker Compose 구성(Nginx · API 서비스 · 실시간 통역 · PostgreSQL · Redis)을 담습니다.

| 문서 | 내용 |
|---|---|
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | 아키텍처 요약 (최종) |
| [`docs/notion/06_서비스_아키텍처_최종.md`](docs/notion/06_서비스_아키텍처_최종.md) | 서비스 아키텍처 · 비용 · 서버 사양 비교 |
| [`docs/notion/API_명세서_최종.md`](docs/notion/API_명세서_최종.md) | API 명세서 |
| [`docs/notion/ERD_최종.md`](docs/notion/ERD_최종.md) | ERD (콘텐츠 DB · 운영 DB · Redis · 정적 파일 · 기기 저장) |
| [`docs/notion/기능명세서_최종.md`](docs/notion/기능명세서_최종.md) | 기능 명세서 (화면별) |
| `deploy/app` · `deploy/db` · `deploy/monitoring` | 배포(CD) · DB 백업·대기 DB · 알람 |

## 구성

```
폰 ── CloudFront ─┬─ /api/*  → EC2 :80 Nginx ─→ api      (REST, :8000) ─┬→ db (PostgreSQL + pgvector)
                  ├─ /ws/*   ─────────────────→ realtime (WS,   :8001) ─┼→ redis (세션 상태 · 자막 Pub/Sub)
                  │                                                       ├→ OpenAI(GPT-6 Luna) · Bedrock(Titan 임베딩)
                  │                                                       └→ Amazon Transcribe · Amazon Translate
gunggeum.kr ── CloudFront ── S3 (앱 · visit/ · servermap/ · photos/ · audio/)
```

```
gunggeum-be/
├─ docker-compose.yml   nginx · api · realtime · db · redis
├─ .env.example         키·설정 양식 → .env 로 복사
├─ nginx/               라우팅 · IP 별 속도 제한 · JSON 에러 · WebSocket 3시간
├─ db/                  콘텐츠 DB 초기 데이터 (팀 deploy/db 복사본, 문서 585개 + 임베딩)
├─ docs/                ARCHITECTURE.md · notion/ (아키텍처 · API · ERD · 기능명세서 최종) · diagrams/
├─ deploy/              app (CD · 공지 수집 타이머) · db (백업 · 대기 DB) · monitoring (알람 지표)
├─ stt-server/          (예전 안) 집 서버 Whisper 음성 인식. 운영은 Amazon Transcribe 라 쓰지 않음
└─ api/                 api · realtime 두 컨테이너가 같은 코드를 씀
   ├─ app/
   │  ├─ main.py          api 컨테이너 앱
   │  ├─ factory.py       앱 만들기 (REST / WS 선택)
   │  ├─ routes/          content.py 질문·카드·코스 · sessions.py 세션 · ops.py 일정·공지·집계 · admin.py·stats.py·guide_access.py 운영자
   │  ├─ live/            realtime 컨테이너: routes.py WS · pipeline.py 후처리→번역→카드 링크
   │  │                   · stt.py (transcribe · whisper_http · none) · hints.py 위치별 사전 · postcorrect.py
   │  │                   · luna_correct.py · luna_translate.py · translate.py · hub.py (Redis 구독 공유)
   │  ├─ core.py          팀 로직(vendor) 연결
   │  ├─ db.py · store.py 운영 DB 테이블 · Redis 키
   │  ├─ collect.py       공지 자동 수집 (제목·날짜·링크만 초안으로)
   │  └─ cli.py           운영자 도구 (해설 일정 · 공지 입력 · 공지 수집)
   ├─ vendor/gunggeum_server/   AI 리포 gunggeum-ai-llm-gps 복사본 (수정 금지, 출처는 SOURCE.md)
   ├─ data/               위치별 STT 힌트 · 번역 용어집 (AI 리포 gunggeum-ai-stt 복사본)
   └─ tests/              자동 테스트 316개
```

## API

서버를 띄우면 http://localhost:8080/api/docs 에서 REST를 직접 눌러 볼 수 있습니다 (WebSocket은 Swagger에 안 나옴).

| 메서드 | 경로 | 화면 | 비고 |
|---|---|---|---|
| POST | `/api/ask` | T-41~T-44 | 팀 로직 `ask.reply`. 선택 `language`(ko·en·th) · `history`(후속 질문) · `here`(지금 있는 곳) · `nearest`(코스 출발) |
| GET | `/api/card?id=` | PNC | 팀 로직 `cards.card`, 하루 캐시 |
| POST | `/api/course` | T-14, T-15 | 팀 로직 `course.Planner`. `request` 1~300자 (넘으면 400), 선택 `nearest`(그 권역에서 출발) |
| GET | `/api/health` | 배포 확인 | `{"status":"ok","version":...}`, DB·LLM 안 부름. `?deep=1` 이면 DB 까지 |
| GET | `/api/notices?lang=&since=` | T-10, T-50 | 번역 없으면 한국어 원문(`lang: ko`) |
| GET | `/api/tours/today` | T-30 | |
| POST | `/api/sessions` | G-01 | `consent` 필수, 접근 코드가 있으면 `accessCode` 필수(1회용 초대 코드도 됨), 선택 `tourTime` |
| GET | `/api/sessions/{code}` | T-31, G-02 | |
| POST | `/api/sessions/{code}/end` | G-03 | `Authorization: Bearer <guideToken>` |
| GET | `/api/sessions/{code}/summary` | T-32, G-04 | |
| POST | `/api/stats/visits` | T-51 | 204, 오늘 ±1일만 |
| WS | `/ws/sessions/{code}/guide?token=` | G-03 | 음성(binary, PCM 16kHz 조각) · `location` · `mic` · `ping` · (개발용) `text` |
| WS | `/ws/sessions/{code}/listen?lang=en` | T-31 | `subtitle` · `gap` · `mic` · `session_ended` · `pong` |

| GET · POST | `/api/admin/notice-drafts` | 운영자 | 자동 수집한 공지 초안 목록 · 번역 미리보기 · 승인 · 거절. 승인한 것만 공개 |
| GET | `/api/admin/stats/visits`, `/api/admin/stats/sessions` | 운영자 | 익명 방문 집계(기간·장소·언어·사건별, `format=csv`) · 해설 세션 집계 조회. 합계 숫자만 |
| GET · POST | `/api/admin/guide-access-code`, `/rotate`, `/api/admin/guide-invites` | 운영자 | 해설사 접근 코드 상태·재발급(.env 보다 우선, 해시만 저장) · 1회용 초대 코드·QR(`format=png`) |
| POST · GET · DELETE | `/api/admin/notices`, `/api/admin/tours` | 운영자 | 공지·해설 일정 입력. `Authorization: Bearer <ADMIN_TOKEN>` (비우면 꺼짐) |
| GET | `/api/dev/live-tester` | 개발용 | 라이브 투어 브라우저 테스트 페이지 (`DEV_TOOLS=1`일 때만) |

에러는 모두 `{"error": "..."}`. 질문·코스가 AI 호출 한도에 걸리면 503 + `Retry-After: 10`(관람객 언어 문구). WebSocket 닫는 코드: 4400 잘못된 언어 · 4401 토큰 오류 · 4404 없는 세션 · 4410 끝난 세션 · 1013 잠시 후 다시 연결.

## 실행

### 1. 설정
```bash
cp .env.example .env
```
키 없이도 전부 뜹니다. 질문·카드·코스만 `OPENAI_API_KEY`·AWS 키가 있어야 답하고, 라이브 투어는 기본값(`STT_PROVIDER=none`, `TRANSLATE_PROVIDER=echo`, `ALLOW_TEXT_INPUT=1`)이면 해설사 소켓에 문장을 직접 넣어 흐름을 확인할 수 있습니다.

실제 음성으로 확인하려면 AWS 키(또는 EC2 역할)를 두고 `.env`에 `STT_PROVIDER=transcribe`, `TRANSLATE_PROVIDER=aws`, `TRANSCRIBE_VOCABULARY_PREFIX=gungeum-`, `TRANSCRIBE_VOCABULARY=gungeum-gyeongbokgung-ko`, `TRANSLATE_TERMINOLOGY=gungeum-ko`를 넣습니다. 자막 번역에 Luna 를 쓰려면 `OPENAI_API_KEY`와 `TRANSLATE_LUNA=1`. (예전 안인 집 서버 Whisper 는 `stt-server/` 와 `STT_PROVIDER=whisper_http`)

### 2. 전부 띄우기
```bash
docker compose up -d --build
```
```bash
curl http://localhost:8080/api/health
```

### 3. 테스트
db 컨테이너가 떠 있어야 운영 DB 테스트가 돕니다 (없으면 건너뜀).
```bash
cd api && python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt && .venv/bin/pytest -q
```

### 라이브 투어 직접 시험
http://localhost:8080/api/dev/live-tester 에서 세션 만들기 → 해설사·관람객 소켓 연결 → 위치·마이크·문장(또는 녹음) 보내기 → 자막·카드 확인까지 할 수 있습니다. 두 탭에서 열어 해설사와 관람객을 나눠도 됩니다.

### 운영자 도구 (해설 일정 · 공지)
`/api/docs` 오른쪽 위 **Authorize** 버튼에 `ADMIN_TOKEN` 값(앞에 Bearer 없이)을 넣은 뒤 `/api/admin/*` 항목을 실행하거나, 서버에서 명령으로 넣습니다.
```bash
docker compose exec api python -m app.cli tours add 2026-10-27 10:00 11:00 13:00 14:00 15:00 16:00
```
```bash
docker compose exec api python -m app.cli notices add --type tour_cancelled --title "오늘 14:00 영어 해설 우천 취소" --body "..." --translate
```

### API만 직접 띄우기 (코드 고칠 때)
```bash
docker compose up -d db redis
```
redis 포트는 밖으로 안 열려 있으므로, 직접 띄울 때는 `docker-compose.yml`의 redis에 `ports: ["127.0.0.1:6379:6379"]`를 잠깐 추가합니다.
```bash
cd api && set -a && . ../.env && set +a && .venv/bin/uvicorn app.main:app --reload --port 8000
```

## 온프레미스 개발 서버 공개 (Cloudflare Tunnel)
배포 단계 전까지는 팀 장비에서 돌리고, 이미 있는 Cloudflare 도메인의 서브도메인으로 HTTPS 공개합니다. 폰에서 마이크·GPS를 쓰려면 HTTPS가 필요합니다.

1. Cloudflare 대시보드 → Zero Trust → Networks → Tunnels → 터널 만들기(Docker) → **토큰**을 `.env`의 `CLOUDFLARE_TUNNEL_TOKEN`에 넣음
2. 같은 터널의 Public Hostname: `gunggeum-dev.<도메인>` → 서비스 `HTTP` · `nginx:80`
3. `.env`: `PUBLIC_BASE_URL=<관람객 앱 주소>` (QR 참여 링크 앞부분. API 주소가 아니라 앱 화면이 열리는 주소), FE 개발 서버가 다른 주소면 `CORS_ORIGINS`에 추가
4. 띄우기
```bash
docker compose --profile tunnel up -d
```
- Nginx는 기본으로 이 PC 안(`127.0.0.1`)에서만 받으므로 밖에서는 터널로만 들어옵니다. 관람객 IP는 Cloudflare의 `CF-Connecting-IP`로 구분합니다 (요청 제한 기준).
- `/api/docs`, `/api/dev/*`, `/api/admin/*`는 Cloudflare Access(무료, 팀원 이메일 로그인)로 막아 두는 것을 권장합니다.

## 배포 메모 (EC2 c7g.large, Private subnet)
- 자세한 구성은 [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md). 배포는 GitHub Actions(`deploy.yml`) → OIDC 역할 → SSM 명령(`deploy/app`), DB 백업·대기 DB 는 `deploy/db`, 알람 지표는 `deploy/monitoring`.
- 앱 서버는 공인 IP 없이 CloudFront VPC 오리진으로만 들어옴. `HTTP_BIND=0.0.0.0`, `HTTP_PORT=80`.
- CloudFront `/api/*`·`/ws/*` 동작: 캐시 끔(`/api/card`만 캐시 허용), 오리진 요청 정책에 `CloudFront-Viewer-Address` 헤더 포함 (Nginx 속도 제한이 관람객 IP를 씀), 캐시 정책에 `Authorization` 포함(운영자 API).
- CloudFront 오리진 응답 제한 시간 기본 30초 → 코스(10~20초) 여유를 위해 60초 권장.
- 운영 `.env`: `ADMIN_TOKEN` 채움(접근 코드는 운영자 API 로 발급), `STT_PROVIDER=transcribe` + `TRANSCRIBE_VOCABULARY_PREFIX`·`TRANSCRIBE_VOCABULARY`, `STT_HINTS_PATH`(위치별 힌트), `TRANSLATE_PROVIDER=aws` + `TRANSLATE_TERMINOLOGY`, `TRANSLATE_LUNA=1`, `ALLOW_TEXT_INPUT=0`, `PUBLIC_BASE_URL=https://gunggeum.kr`(관람객 앱 주소 — API CloudFront 주소를 넣으면 QR 참여 링크 `/live/GB-xxxx` 가 404), `GUIDE_INVITE_BASE_URL=https://gunggeum.kr`.
- EC2에는 Bedrock(Titan)·Translate·Transcribe 권한 IAM 역할을 붙이고 AWS 키 두 개는 비움. `OPENAI_API_KEY`는 `.env`(또는 Secrets Manager)에만.
