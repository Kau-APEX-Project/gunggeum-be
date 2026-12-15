# GungGeum(宮今) API 명세서

- 버전: v1.0 (이전: v0.2, 2026-10-26)
- 작성일: 2026-12-16
- 작성: Team APEX · 김병진 (BE)
- 기준: 백엔드 `develop`(`d08a114`), 프론트엔드 `main`(`278a902`)
- 함께 보는 문서: 기능 명세서 v1.0 · ERD v1.0 · [서비스 아키텍처](../ARCHITECTURE.md) · 서버를 띄우면 `/api/docs` (Swagger)

화면과 서버 사이의 모든 인터페이스를 한 문서에 모았습니다. 서버 REST API, 정적 파일, 폰 JS 모듈, 라이브 투어 WebSocket을 다룹니다. 여기 적힌 API는 모두 구현되어 운영 중입니다.

## 0. 변경 이력

| 버전 | 날짜 | 내용 |
| --- | --- | --- |
| v0.1 | 2026-10-21 | 초안. 구현 3개(ask·card·course) + 초안 10개 |
| v0.2 | 2026-10-26 | 13개 모두 구현. 해설사 소켓에 `location` 추가 |
| **v1.0** | 2026-12-16 | 지금 코드에 맞춰 다시 정리. 운영자 API 15개, 이어 묻기와 현재 위치(`history`·`here`·`nearest`), 공지 원문 링크(`sourceUrl`) 추가. 해설사 음성을 PCM 스트리밍으로, 자막 번역을 GPT-6 Luna 기준으로 고침 |

---

## 1. 개요

### 1.1 구성

| 구분 | 담당 | 내용 |
| --- | --- | --- |
| API 서비스 | BE·AI | REST JSON API (`/api/*`). 질의응답, 카드, 코스, 세션, 일정, 공지, 집계 |
| 실시간 통역 | BE | WebSocket (`/ws/*`). 라이브 투어 자막. 음성 인식은 Amazon Transcribe |
| 정적 파일 | BE·FE | S3 + CloudFront. 지도, POI, 판정 존, 사진, 음성 해설, 카메라 모델 |
| 폰 모듈 | FE | `judge.mjs` (방문 판정), `route.mjs` (길찾기). 서버 호출 없음 |

### 1.2 공통 규칙

| 항목 | 규칙 |
| --- | --- |
| Base URL | `https://{host}/api`. `{host}`는 API용 CloudFront 주소이며 앱 주소(`gunggeum.kr`)와 다름. 개발: `http://localhost:8080/api` |
| 형식 | 요청·응답 모두 `application/json; charset=utf-8` |
| 인증 | 없음 (관광객 익명). 세션 생성은 가이드 접근 코드, 세션 종료·해설사 소켓은 가이드 토큰, 운영자 API는 `ADMIN_TOKEN` |
| 언어 코드 | 요청·응답 모두 `ko` · `en` · `th` (서버가 팀 로직의 `한국어`·`English`·`ภาษาไทย`와 변환) |
| 문자 길이 | `question`·`request` 1~300자 (글자 수 기준). 넘으면 400 |
| 시각 | ISO 8601, KST (`2026-10-21T14:00:00+09:00`) |
| CORS | 앱과 API의 주소가 다르므로 `CORS_ORIGINS` 환경 변수에 적은 출처만 허용 |

### 1.3 에러 형식

모든 에러는 같은 형식입니다. 앱은 문구를 그대로 보이지 말고 **상태 코드로 분기**합니다.

```json
{ "error": "<에러 설명 문구>" }
```

| 코드 | 의미 | 발생 조건 | 서버 문구 | 앱 처리 |
| --- | --- | --- | --- | --- |
| 400 | 잘못된 요청 | JSON 아님, 필수 필드 없음·빈 문자열, 300자 초과, 허용되지 않는 값(언어·event 등), `consent` false | `본문이 JSON 이 아닙니다` / `<필드> 값을 확인하세요` / `음성 미저장 동의(consent)가 필요합니다` | 입력 확인 문구 |
| 401 | 토큰 없음·틀림 | 세션 종료의 가이드 토큰, 운영자 API의 관리자 토큰 | `가이드 토큰이 필요합니다` / `관리자 토큰이 필요합니다` | 해설사 화면 재진입 |
| 403 | 접근 코드 틀림 | 세션 생성 시 `accessCode` 불일치·만료. 서버에 `ADMIN_TOKEN`이 없을 때의 운영자 API | `가이드 접근 코드가 올바르지 않습니다` / `관리자 기능이 꺼져 있습니다` | 코드 다시 입력 |
| 404 | 없음 | 없는 카드 id·세션 코드·경로 | `없는 카드` / `없는 세션` / `없는 경로` | "찾을 수 없음" 문구 |
| 409 | 이미 있음 | 운영자 API: 같은 원문 URL의 공지, 이미 처리한 초안 | `같은 원문 URL 의 공지가 이미 있습니다` / `이미 처리한 초안입니다` | 운영자 API에서만 나옴 |
| 429 | 요청 과다 | Nginx IP별 제한 (§1.4) | `요청이 너무 많습니다. 잠시 후 다시 시도하세요` | S-06 표시 후 재시도 안내 |
| 500 | 서버 오류 | LLM 오류 등 처리 실패 (내부 메시지는 로그에만) | `답변을 만들지 못했습니다` | 일반 오류 문구 + 재시도 버튼 |
| 503 | 준비 중 | 서버 재시작·배포 중, DB·Redis 연결 안 됨 | `서버를 준비 중입니다` | 잠시 후 재시도 |
| 503 | AI 호출 한도 | `/api/ask`·`/api/course` 에서 AI 호출 한도 초과 (Bedrock 임베딩·OpenAI). `Retry-After: 10` 헤더. 문구는 `language`(없으면 질문 글자)에 맞춰 ko·en·th | `지금 질문이 많아 답변을 만들지 못했어요. 잠시 후 다시 물어봐 주세요.` / `We are receiving a lot of questions right now. Please try again in a moment.` / 태국어 | `error` 문구를 그대로 보여 주고 10초 뒤 재시도 |
| 504 | 시간 초과 | 60초 초과 (Nginx) | `답변이 너무 오래 걸립니다` | "시간이 오래 걸리고 있어요" + 재시도 |

### 1.4 요청 제한 (429)

| 경로 | 기준 | 순간 허용 |
| --- | --- | --- |
| `POST /api/ask`, `POST /api/course` | 관광객 IP당 분당 30회 | 10회 |
| `POST /api/sessions` | IP당 분당 5회 | 3회 |
| `POST /api/stats/visits` | IP당 분당 30회 | 10회 |
| `/api/admin/*` | IP당 분당 30회 | 10회 |
| 그 밖의 `/api/*` (`/api/health` 제외) | IP당 분당 120회 | 60회 |
| `/ws/*` 연결 | IP당 연결 시도 분당 120회, 동시 연결 100개 | 60회 |

관광객 IP는 CloudFront가 붙이는 `CloudFront-Viewer-Address` 헤더로 구분합니다 (CloudFront 오리진 요청 정책에 이 헤더를 넣어야 함). Cloudflare Tunnel로 여는 개발 서버는 `CF-Connecting-IP`를 씁니다.

요청 본문은 64KB까지 받습니다.

### 1.5 엔드포인트 한눈에 보기

**관광객·해설사용 13개**

| 메서드 | 경로 | 화면 | 설명 |
| --- | --- | --- | --- |
| POST | `/api/ask` | T-41, T-42, T-43, T-44 | §2.1 |
| GET | `/api/card` | PNC, T-11, T-12, T-15, T-21, T-22, T-51 | §3.1 |
| POST | `/api/course` | T-14, T-15 | §4.1 |
| GET | `/api/health` | 배포 확인 | §6.1 |
| GET | `/api/notices` | T-10 배너, T-50 | §6.2 |
| POST | `/api/stats/visits` | T-51 (익명 집계) | §6.3 |
| GET | `/api/tours/today` | T-30 | §7.1 |
| POST | `/api/sessions` | G-01 | §7.2 |
| GET | `/api/sessions/{code}` | T-30, T-31 진입 | §7.3 |
| POST | `/api/sessions/{code}/end` | G-03 | §7.4 |
| GET | `/api/sessions/{code}/summary` | T-32 | §7.5 |
| WS | `/ws/sessions/{code}/guide` | G-03 | §7.6 |
| WS | `/ws/sessions/{code}/listen` | T-31 | §7.6 |

**운영자용 15개** (화면 없음)

| 메서드 | 경로 | 설명 |
| --- | --- | --- |
| GET | `/api/admin/stats/visits`, `/api/admin/stats/sessions` | 집계 조회 §6.4 |
| GET | `/api/admin/guide-access-code` | 해설사 접근 코드 상태 §6.5 |
| POST | `/api/admin/guide-access-code/rotate`, `/api/admin/guide-invites` | 새 코드, 초대 QR §6.5 |
| POST · GET · DELETE | `/api/admin/notices` | 공지 추가·목록·삭제 §6.6 |
| GET | `/api/admin/notice-drafts` | 자동 수집한 초안 목록 §6.7 |
| POST | `/api/admin/notice-drafts/{id}/preview` · `/approve` · `/reject` | 번역 미리 보기·승인·거절 §6.7 |
| POST · GET · DELETE | `/api/admin/tours` | 해설 일정 추가·목록·삭제 §6.8 |

개발용으로 `GET /api/dev/live-tester`(라이브 투어 브라우저 시험 페이지)가 있습니다. `DEV_TOOLS=1`일 때만 열리고 운영에서는 404입니다.

---

## 2. 질의응답

### 2.1 `POST /api/ask` — 질문하기

화면: T-41 Chat answer, T-42 No-evidence, T-43 Chat route, T-44 Nearby amenities · 소요 2~9초 (길 찾기 약 2~4초)

질문 하나를 받아 답변과, 필요하면 폰이 할 일(`action`)을 돌려줍니다. 서버는 대화를 저장하지 않습니다. 이어 묻기는 앱이 보낸 최근 대화로 처리합니다.

**요청**

| 필드 | 타입 | 필수 | 설명 |
| --- | --- | --- | --- |
| `question` | string | O | 1~300자, 한·영·태. 넘으면 400 |
| `language` | string | X | `ko` \| `en` \| `th`. 보내면 그 언어로 답하고, 없으면 질문 글자로 판정 |
| `history` | array | X | 이전 대화 `[{"question", "answer"}]`. 최근 3개만 씀. "거기는 누가 살았어?" 같은 이어 묻기에 사용 |
| `here` | string | X | 지금 있는 곳의 POI id (전각 구역 30m 안일 때, `judge.where()`). "여기 뭐야?"에 사용 |
| `nearest` | string | X | 가장 가까운 POI id (`judge.where(Infinity)`). 코스 요청의 출발 위치로 사용 |

```json
{
  "question": "Who lived there?",
  "language": "en",
  "history": [{ "question": "What is Gyotaejeon?", "answer": "..." }],
  "here": "place:gyotaejeon",
  "nearest": "place:gyotaejeon"
}
```

`history`·`here`·`nearest`는 형식이 틀리거나 모르는 값이면 400을 내지 않고 무시합니다. 좌표는 받지 않습니다.

**응답 200**

| 필드 | 타입 | 설명 |
| --- | --- | --- |
| `answer` | string | 답변 본문. 고유명사는 카드 링크 포함 (§2.2) |
| `language` | string | 답변 언어 `ko` \| `en` \| `th` |
| `action` | object \| null | 폰이 할 일. 일반 질문이면 `null` |
| `action.type` | string | `route` \| `amenity` \| `course` |
| `action.to` | string | `type=route`일 때 목적지 POI id (`pois.json`의 `id`, 예 `place:gyotaejeon`) |
| `action.category` | string | `type=amenity`일 때 `restroom` \| `bench` \| `water` |
| `action.course` | object | `type=course`일 때 코스. `/api/course` 응답의 `course`와 같은 모양 (§4.1). 앱은 답변에 "지도에서 이 코스 보기" 카드를 붙임 |

**예시: 일반 질문 (T-41)**

```json
{
  "answer": "[Gyeonghoeru (Banquet Pavilion)](card:b-173) stands on a man-made pond ...",
  "language": "en",
  "action": null
}
```

**예시: 근거 없음 (T-42)**

```json
{
  "answer": "The documents do not cover the number of roof tiles on Gyeonghoeru.",
  "language": "en",
  "action": null
}
```

**예시: 길 묻기 (T-43)**

```json
{
  "answer": "[Gyotaejeon (Queen’s Bedchamber)](card:b-164) was the queen's residence ...",
  "language": "en",
  "action": { "type": "route", "to": "place:gyotaejeon" }
}
```

**예시: 근처 편의시설 (T-44)**

```json
{
  "answer": "Showing the nearest restrooms on the map.",
  "language": "en",
  "action": { "type": "amenity", "category": "restroom" }
}
```

**예시: 질문 칸의 코스 요청** ("왕비에 대한 코스 만들어줘", "40분 코스 짜줘")

```json
{
  "answer": "왕비의 생활 공간을 중심으로 코스를 짰습니다. [교태전](card:b-164) ...",
  "language": "ko",
  "action": {
    "type": "course",
    "course": {
      "minutes": 60,
      "start": "place:gwanghwamun-gate",
      "stops": [
        { "id": "place:gyotaejeon", "stayMin": 10 },
        { "id": "nature:향원지", "stayMin": 3 }
      ]
    }
  }
}
```

> 예시의 카드 id·이름은 실제 DB 값입니다 (경회루 b-173, 교태전 b-164, 근정전 b-160, 월대 t-24).

**서버 처리 순서** (팀 로직 `ask.reply` 확인)

```mermaid
flowchart LR
  Q[question] --> L["답변 언어: language 필드 또는 질문 판정"]
  L --> I{의도 분류 LLM}
  I -- 편의시설 --> A[category + 언어별 고정 문장] --> AA[action: amenity]
  I -- 길 묻기 --> R[목적지 문서 고정 + 2~3문장 소개] --> AR[action: route]
  I -- 코스 요청 --> C["/api/course 와 같은 코스 짜기"] --> AC[action: course]
  I -- 일반 질문 --> T[외국어면 한국어로 번역]
  T --> S[벡터 검색 Titan + 키워드 검색 BM25]
  S --> P[LLM이 근거 문서 최대 8개 선택]
  P --> G[GPT-6 Luna 답변]
  G --> N[action: null]
```

- 편의시설은 의도 분류 1회만, 길 묻기는 의도 분류 + 소개 답변 2회 (검색·고르기 없이 목적지 문서 고정). 일반 질문은 최대 4회 (의도 · 번역 · 고르기 · 답변)

**답변 언어 판정 (`language`가 없을 때)**

1. "영어로", "in English", "태국어로", "in Thai" 같은 요청이 있으면 그 언어
2. 태국 문자가 있으면 `th`
3. 한글이 있으면 `ko`, 없으면 `en`

**규칙**

- 답변은 넣은 DB 문서(전각 문서 + 용어집)에 있는 사실만 씀
- 문서에 없으면 언어별 정해진 문장으로 답함. 일부만 있으면 그 부분만 답하고 빠진 부분을 한 문장으로 밝힘
- 길 묻기 `answer`는 2~3문장 소개만 쓰고 방향은 쓰지 않음. 목적지는 DB에 문서가 있는 전각만
- `action`이 있으면 앱은 `route.mjs`로 처리 (§5.2)

### 2.2 카드 링크 형식

`answer` 안의 고유명사는 이름마다 처음 한 번만 링크로 표시합니다. 링크는 답변에 쓴 근거 문서의 이름에만 붙으므로 출처 역할을 합니다 (팀 로직 `cards.link_names`).

```
[표시 이름](card:<cardId>)
```

- `cardId`: `b-<serial>` (전각) 또는 `t-<no>` (용어)
- 앱은 `card:` 링크를 빨간 밑줄 고유명사로 렌더링하고, 탭하면 `GET /api/card?id=<cardId>`로 PNC를 엶. 일반 링크로 열지 않음
- 같은 표기를 라이브 자막(`subtitle.text`)과 코스 설명에서도 씀

---

## 3. 카드

### 3.1 `GET /api/card` — 고유명사 카드

화면: PNC, 전각 목록·상세, 코스·인식 결과, 여권. DB만 쓰므로 OpenAI가 멈춰도 동작합니다.

**쿼리**

| 이름 | 타입 | 필수 | 설명 |
| --- | --- | --- | --- |
| `id` | string | O | `b-<serial>` 전각, `t-<no>` 용어 |

```
GET /api/card?id=b-160
```

**응답 200**

| 필드 | 타입 | 설명 |
| --- | --- | --- |
| `id` | string | 요청한 카드 id |
| `type` | string | `building` \| `term` |
| `name` | string | 한글 이름 |
| `name_en` | string \| null | 영어 이름 `음역 (짧은 뜻)` |
| `name_th` | string \| null | 태국어 이름 `음역 (짧은 뜻)` |
| `text` | string | 한국어 설명. 전각은 문단을 합친 전체 설명 |
| `text_en` | string \| null | 영어 설명. 문단 하나라도 번역이 없으면 null |
| `text_th` | string \| null | 태국어 설명. 같은 규칙 |
| `category` | string \| null | 용어 분류. **전각 카드는 항상 null** |
| `photo` | string \| null | `/photos/<serial>.jpg` (CloudFront 기준). 라이선스가 있는 전각 사진만, 용어는 null |
| `photo_license` | string \| null | 사진 라이선스 |
| `photo_source` | string \| null | 사진 출처 |

```json
{
  "id": "b-160",
  "type": "building",
  "name": "근정전",
  "name_en": "Geunjeongjeon (Throne Hall)",
  "name_th": "คึนจองจอน (ท้องพระโรง)",
  "text": "…",
  "text_en": "…",
  "text_th": "…",
  "category": null,
  "photo": "/photos/160.jpg",
  "photo_license": "공공누리 제1유형",
  "photo_source": "…"
}
```

**앱 처리**

- 화면 언어에 맞는 `name_*`, `text_*`를 쓰고, null이면 한국어 `text`를 씀
- 사진을 보이면 `photo_license`, `photo_source`를 함께 표시
- 받은 카드는 앱이 켜져 있는 동안 다시 받지 않음
- 응답 헤더 `Cache-Control: public, max-age=86400` (카드 내용은 문서 배치로만 바뀜)

**에러:** 400 (`id` 없음), 404 (없는 id 또는 형식이 `b-숫자`·`t-숫자`가 아님)

---

## 4. 코스 추천

### 4.1 `POST /api/course` — 코스 만들기

화면: T-14 Route input → T-15 Route result · 소요 6~15초

**요청**

| 필드 | 타입 | 필수 | 설명 |
| --- | --- | --- | --- |
| `request` | string | O | 1~300자 자유 문장. 예: "왕비 이야기 위주로 40분". 시간이 없으면 60분. 넘으면 400 |
| `language` | string | X | `ko` \| `en` \| `th`. `/api/ask`와 같은 규칙 |
| `nearest` | string | X | 가장 가까운 POI id. 그 권역에서 출발하고 돌아옴. 없으면 `here`, 둘 다 없거나 모르는 id면 광화문 |
| `here` | string | X | 지금 있는 곳의 POI id. `nearest`가 없을 때만 씀 |

앱은 고른 시간과 관심사를 한 문장으로 바꿔 `request`에 넣습니다 (예: 60분 + 정원 → "정원 위주로 60분").

```json
{ "request": "a quiet 30-minute walk" }
```

**응답 200**

| 필드 | 타입 | 설명 |
| --- | --- | --- |
| `answer` | string | 코스를 이렇게 짠 이유 + 곳마다 볼 것. 카드 링크 포함, 시간·거리 숫자 없음 |
| `language` | string | `ko` \| `en` \| `th` |
| `course.minutes` | integer | 요청에서 읽은 가용 시간 (분) |
| `course.start` | string | 출발 곳 POI id (보낸 위치가 없거나 모르는 id면 `place:gwanghwamun-gate`) |
| `course.stops[]` | array | 들를 곳. 걷는 순서. LLM은 곳만 고르고 순서는 코드가 계산: 걷기 합이 가장 짧은 순서를 기준으로, 1분 안쪽 차이면 지나가는 길에 들르는 순서. 시간 안에 갈 곳이 없으면 빈 배열 |
| `course.stops[].id` | string | 전각 = `pois.json`의 `id` (예 `place:gyotaejeon`), 자연 지점 = `nature:<이름>` (`servermap/data/places.geojson`의 `name`) |
| `course.stops[].stayMin` | integer | 머무는 시간 (분) |

```json
{
  "answer": "This route keeps to the quieter western side ...",
  "language": "en",
  "course": {
    "minutes": 30,
    "start": "place:gwanghwamun-gate",
    "stops": [
      { "id": "place:gyotaejeon", "stayMin": 8 },
      { "id": "nature:향원지", "stayMin": 3 }
    ]
  }
}
```

**서버 처리 (LLM 2회)**

1. 고르기: 권역 해설과 후보 간 걷기 시간표를 보고 LLM이 들를 곳을 고름. 후보 목록 밖은 고르지 못함
2. 순서·시간: 코드가 걷는 순서와 머무는 시간을 정하고 시간을 넘는 곳을 뺌. 출발·도착은 `start`
3. 설명: 고른 곳의 DB 문서로 `/api/ask`와 같은 규칙으로 설명

**앱 처리:** `fitCourse`로 실제 걷기 시간을 다시 계산 (§5.2)

**에러:** 400, 429, 500, 503 (AI 호출 한도, §1.3), 504

---

## 5. 정적 파일과 폰 모듈

### 5.1 정적 파일

CloudFront로 배포합니다. PMTiles 때문에 CloudFront는 HTTP Range 요청을 허용합니다.

| 경로 | 내용 | 사용 화면 |
| --- | --- | --- |
| `servermap/style.json`, `servermap/tiles/palace.pmtiles` | MapLibre 스타일, 배경 타일 | T-10, T-16 |
| `servermap/data/paths.geojson` | 보행 길 (노드 id 배열) → 길 그래프 | T-16, T-43, T-44 |
| `servermap/data/pins.geojson` | 핀 (`category`: gate · hall · event · water · restroom · bench, `name:ko/en/th`) | T-10, T-44 |
| `servermap/data/places.geojson` | 자연 지점 등 장소 (코스의 `nature:<이름>`) | T-15, T-16 |
| `visit/data/pois.json` | POI 71곳: `id`(예 `place:gwanghwamun-gate`), name, category(gate · hall), pin, zoneIds, approachNodes, serial, group | T-11, T-13, T-16, T-51 |
| `visit/data/zones.geojson` | 판정 존(마당·띠·문) 도형 | T-13, T-51 |
| `photos/<serial>.jpg` | 전각 사진 (카드 id `b-<serial>`과 같은 번호) | PNC, T-11, T-12 |
| `audio/<serial>_<한글 이름>_<언어>.mp4` | 음성 해설 (예 `audio/160_근정전_en.mp4`). 영어·태국어, 전각 71곳 | T-12 |
| `audio/<serial>_<한글 이름>_<언어>.json` | 문장별 시작·끝 시각 | T-12 가사 화면 |
| `camera/` | 카메라 전각 인식 모델 | T-20 |

### 5.2 폰 JS 모듈

서버를 호출하지 않고, 좌표를 서버로 보내지 않습니다. FE 저장소 `src/visit/`에 있습니다. 아래의 `g`는 `buildGraph(paths)`로 만든 길 그래프, `here`는 현재 위치 `[경도, 위도]`입니다.

#### `route.mjs`

| 함수 | 입력 | 출력 | 화면 |
| --- | --- | --- | --- |
| `routeTo(g, here, poi)` | 목적지 POI | 경로 좌표, 거리(m), 걷기 시간(분) | T-12, T-43, T-16 |
| `nearestAmenities(g, here, pins, category, k = 3)` | 지도 핀, `restroom` \| `bench` \| `water` | 가까운 3곳과 각각의 경로 | T-44 |
| `fitCourse(g, here, stops, minutes, end = here)` | 코스 경유지(핀·접근 노드 포함), 시간, 끝점 | 시간에 맞춘 경유지, 끝점까지의 길, 뺀 곳과 이유(`unknown` · `path` · `time`) | T-15, T-16 |
| `nextStop(g, here, pois, visited)` | 전각 목록, 이미 간 곳 | 아직 안 간 곳 중 가장 가까운 곳과 경로 | 지금 화면에서는 쓰지 않음 |

- 길 그래프: `paths.geojson` → 노드·간선, 다익스트라 최단 경로

#### `judge.mjs`

| 항목 | 내용 |
| --- | --- |
| 입력 | Geolocation 위치 (좌표, 정확도, 시각) |
| 만들기 | `createJudge(zones, pois, opts, saved)`, 위치가 올 때마다 `update({lat, lng, accuracy, t})` |
| 이벤트 `audio` | 판정 존 안에 7초 → T-13 알림. 같은 곳은 30분에 한 번 |
| 이벤트 `stamp` | 판정 존 안에 25초 → T-51 도장, T-16 다음 경유지 |
| 이벤트 `enter` · `exit` | 존에 들어옴·나감 |
| `where(near = 30)` | 지금 있는 곳의 POI id. `/api/ask`의 `here`(30m)와 `nearest`(`Infinity`)에 씀 |
| 필터 | 오차 25m 초과 위치 버림. 스탬프 체류는 오차 15m 이내만 셈. 초속 5m보다 빠른 이동은 버림 |
| 저장 | `judge.saved()` → `{ visited: [poiId], lastAudio: { poiId: t } }`, localStorage에 저장해 다음 방문 때 복원 |

---

## 6. 운영

### 6.1 `GET /api/health` — 상태 확인

로드밸런서·배포 확인용입니다. DB·LLM을 부르지 않습니다.

```json
{ "status": "ok", "version": "<배포 커밋 해시>" }
```

`?deep=1`이면 DB까지 확인합니다. 정상이면 위 응답에 `"db": "ok"`가 붙고, DB에 연결할 수 없으면 3초 안에 503입니다. LLM은 부르지 않습니다.

### 6.2 `GET /api/notices` — 공지 목록

화면: T-10 공지 배너, T-50 Notices

**쿼리**

| 이름 | 값 | 설명 |
| --- | --- | --- |
| `lang` | `en` (기본) \| `th` \| `ko` | 이 언어 번역이 있으면 번역, 없으면 한국어 원문 (`lang: "ko"`로 표시) |
| `since` | ISO 시각 (선택) | 이 시각 이후 게시된 공지만 |

**응답 200** (최신순 최대 20건)

```json
{
  "notices": [
    {
      "id": "n-20261021-01",
      "type": "tour_cancelled",
      "title": "Today 14:00 English tour cancelled due to rain",
      "body": "…",
      "publishedAt": "2026-10-21T09:10:00+09:00",
      "lang": "en",
      "sourceUrl": "https://…"
    }
  ]
}
```

- `type`: `tour_cancelled` \| `weather` \| `event_change`
- `id`: `n-<날짜>-<순번>`
- 배너에는 가장 최근 공지 1건을 표시
- `sourceUrl`: 원문 링크. 없으면 `null`
- 입력은 운영자 API(§6.6)로 하거나, 자동 수집한 초안(§6.7)을 승인합니다

### 6.3 `POST /api/stats/visits` — 방문 익명 집계

화면: T-51. 방문 기록 자체는 기기에만 있고, 서버에는 날짜·POI·언어·사건별 합계만 +1 합니다.

**요청**

| 필드 | 타입 | 설명 |
| --- | --- | --- |
| `poiId` | string | `pois.json`의 id (예 `place:geunjeongjeon-hall`). 영문·숫자·`:._-` 1~80자 |
| `event` | string | `audio` \| `stamp` |
| `lang` | string | `en` \| `th` \| `ko` |
| `date` | string | `YYYY-MM-DD`. 오늘 ±1일만 받음 |

```json
{ "poiId": "place:geunjeongjeon-hall", "event": "stamp", "lang": "en", "date": "2026-10-21" }
```

- 사용자 식별자, 좌표, 정확한 시각은 보내지 않음
- 운영기관 리포트용

**응답:** 204 No Content

모은 숫자는 운영자가 §6.4 로 꺼내 봅니다.

### 6.4 운영자 집계 조회

화면 없음 (운영기관 리포트용, `/api/docs` 의 Authorize 버튼에 토큰을 넣거나 curl 로 호출). 다른 운영자 API 와 같이 `Authorization: Bearer <ADMIN_TOKEN>` 필요 (서버에 값이 없으면 403, 토큰 없음·틀림 401, 가이드 접근 코드로는 안 됨). 요청 제한은 `/api/admin/*` 와 같음 (§1.4).

내보내는 것은 **합계 숫자뿐**입니다. 해설사 이름, 가이드 토큰, 세션 코드·제목, IP 는 응답에 없습니다. 원본 테이블(`visit_stat`)에도 사용자 식별자·좌표·시각이 없습니다.

#### `GET /api/admin/stats/visits` — 방문 집계

§6.3 으로 쌓인 날짜·장소·언어·사건별 합계를 기간으로 거르고, 원하는 기준으로 묶어 더합니다.

**쿼리**

| 이름 | 기본값 | 설명 |
| --- | --- | --- |
| `from` | `to` 포함 최근 30일의 첫날 | `YYYY-MM-DD` |
| `to` | 오늘 (KST) | `YYYY-MM-DD`. 기간은 최대 366일, `from` > `to` 면 400 |
| `poiId` | (전체) | 이 장소만 (`pois.json` id) |
| `lang` | (전체) | `en` \| `th` \| `ko` |
| `event` | (전체) | `audio` (해설 재생) \| `stamp` (스탬프) |
| `by` | `poi` | 묶음 기준. `date` · `poi` · `lang` · `event` 를 쉼표로 (예 `date,lang`). 빈 값이면 `total` 만 |
| `format` | `json` | `csv` 면 엑셀에서 바로 여는 CSV 파일 (`visits_YYYYMMDD-YYYYMMDD.csv`) |

**응답 200** (`?by=poi,lang&event=stamp`)

```json
{
  "from": "2026-11-07", "to": "2026-12-06",
  "by": ["poiId", "lang"],
  "filters": { "poiId": null, "lang": null, "event": "stamp" },
  "total": { "all": 7, "audio": 0, "stamp": 7 },
  "rows": [
    { "poiId": "place:geunjeongjeon-hall", "lang": "en", "count": 5 },
    { "poiId": "place:geunjeongjeon-hall", "lang": "th", "count": 2 }
  ]
}
```

- `rows` 의 키 순서는 항상 `date` · `poiId` · `lang` · `event` · `count`
- 정렬: `date` 로 묶으면 날짜순(같은 날은 많은 순), 아니면 많은 순
- 장소 이름은 넣지 않음 (`pois.json` 에서 id 로 찾음)

#### `GET /api/admin/stats/sessions` — 라이브 해설 세션 집계

쿼리: `from` · `to` (위와 같음). 세션 시작 날짜(KST) 기준.

```json
{
  "from": "2026-11-07", "to": "2026-12-06",
  "total": { "sessions": 3, "ended": 2, "peakListeners": 17, "languages": { "en": 13, "th": 4 } },
  "days": [
    { "date": "2026-12-05", "sessions": 1, "ended": 1, "peakListeners": 5, "languages": { "en": 5 } },
    { "date": "2026-12-06", "sessions": 2, "ended": 1, "peakListeners": 12, "languages": { "en": 8, "th": 4 } }
  ]
}
```

| 필드 | 설명 |
| --- | --- |
| `sessions` | 만든 세션 수 (진행 중 포함) |
| `ended` | 끝난 세션 수 |
| `peakListeners` | 세션별 최대 동시 청취자의 합. 세션이 끝날 때 기록되므로 진행 중 세션은 0 |
| `languages` | 언어별 최대 동시 청취자의 합 (끝난 세션만) |

### 6.5 해설사 접근 코드 · 초대 QR

화면 없음 (`/api/docs` 의 Authorize 버튼에 ADMIN_TOKEN). 인증·요청 제한은 §6.4 와 같음. 시연·현장에서 서버 `.env` 를 열지 않고 해설사에게 세션 만들기 권한을 주려고 추가.

접근 코드 우선순위: **운영자 API 로 발급한 코드 > 환경 변수 `GUIDE_ACCESS_CODE` > 없음(검사 안 함)**. 발급한 코드는 DB(`guide_access`, 한 줄)에 scrypt 해시만 저장하고, 값은 발급 응답에서 한 번만 보여 줌.

#### `GET /api/admin/guide-access-code` — 상태

| 필드 | 설명 |
| --- | --- |
| `enabled` | 세션 만들기에서 코드를 검사하는지 |
| `source` | `issued`(운영자 API 로 발급) · `env`(.env 값) · `none` |
| `updatedAt` · `updatedBy` | 마지막 발급 시각 · 입력자(`X-Admin-Name`). `issued` 일 때만 |

코드 값은 응답에 없음.

#### `POST /api/admin/guide-access-code/rotate` — 새 코드 발급

본문(선택): `{"code": "..."}` 8~100자, 공백 없음, 그대로(대소문자 구분) 비교. 비우면 서버가 `XXXXX-XXXXX`(헷갈리는 0·O·1·I 제외) 로 만들고, 이 코드는 대소문자·하이픈·공백을 무시하고 비교. 응답 `{"code", "updatedAt", "updatedBy"}`. 발급 즉시 이전 코드와 `.env` 값은 쓸 수 없음.

#### `POST /api/admin/guide-invites` — 1회용 초대 코드 · QR

본문(선택): `{"minutes": 30}` 1~1440. 쿼리 `format=json`(기본) · `png`.

- `json` → 201 `{"invite": "gi_...", "url": "<GUIDE_INVITE_BASE_URL 또는 PUBLIC_BASE_URL>/#invite=gi_...", "expiresAt", "createdBy"}`
- `png` → 201 QR 이미지(`image/png`, `Cache-Control: no-store`, 헤더 `X-Invite-Expires-At`). Swagger 에서 바로 보임

초대 코드는 Redis 에 해시만 저장, 정한 시간이 지나거나 세션을 **한 번** 만들면 사라짐 (세션 저장이 실패하면 남은 시간 그대로 되돌림). 접근 코드가 하나도 설정되지 않았으면 이 기능 전처럼 `accessCode` 를 검사하지 않음. 해설사 앱은 `#invite=` 를 읽어 세션 만들기(G-01) 접근 코드 칸에 넣음 (`#` 뒤는 서버 로그에 남지 않음).

### 6.6 공지 입력

인증은 §6.4와 같습니다. 아래 세 절(§6.6~6.8)은 헤더 `X-Admin-Name`(선택, 40자 이하)으로 누가 했는지 남깁니다.

| 메서드 · 경로 | 요청 | 응답 |
| --- | --- | --- |
| `POST /api/admin/notices` | 아래 본문 | 201, 만든 공지. 같은 `url`의 공지가 있으면 409 |
| `GET /api/admin/notices` | | 최신순 100건. 번역과 입력자 포함 |
| `DELETE /api/admin/notices/{id}` | | 204. 없으면 404 |

```json
{
  "type": "tour_cancelled",
  "title": "오늘 14:00 영어 해설 우천 취소",
  "body": "…",
  "url": "https://…",
  "translations": { "en": { "title": "…", "body": "…" } },
  "translate": true
}
```

- `title` 1~200자, `body` 1~2,000자. `url`·`translations`·`translate`는 선택
- `translate: true`면 넣지 않은 언어를 Amazon Translate로 채움

### 6.7 공지 초안 (자동 수집 → 승인)

서버가 매시간 경복궁 공지 목록에서 제목·날짜·링크를 모아 초안으로 저장합니다. 승인한 것만 관람객에게 나옵니다.

| 메서드 · 경로 | 요청 | 응답 |
| --- | --- | --- |
| `GET /api/admin/notice-drafts` | `?status=pending`(기본) \| `approved` \| `rejected` | `{"drafts": [...], "collect": {"lastOkAt", "lastError", "lastErrorAt"}}` |
| `POST /api/admin/notice-drafts/{id}/preview` | `{"title", "body"}` 한국어 요약 | 영어·태국어 번역. 저장하지 않음 |
| `POST /api/admin/notice-drafts/{id}/approve` | `{"type", "title", "body", "en": {"title", "body"}, "th": {"title", "body"}}` 모두 필수 | 201, 공개된 공지 |
| `POST /api/admin/notice-drafts/{id}/reject` | | 거절한 초안 |

초안 한 건은 `id`, `title`, `date`, `url`, `status`, `noticeId`, `collectedAt`, `decidedBy`, `decidedAt`입니다. 없는 초안은 404, 이미 처리한 초안은 409입니다.

### 6.8 해설 일정 입력

| 메서드 · 경로 | 요청 | 응답 |
| --- | --- | --- |
| `POST /api/admin/tours` | `{"date": "2026-12-18", "times": ["10:00", "14:00"], "durationMin": 60}` | 201, 그 날짜의 일정. 지난 날짜면 400 |
| `GET /api/admin/tours?date=` | | 그 날짜의 일정과 연결된 세션 |
| `DELETE /api/admin/tours?date=&time=` | | 204. 없으면 404 |

시각은 한 번에 24개까지, `durationMin`은 10~240(기본 60)입니다. 같은 날짜·시각을 다시 넣으면 길이만 바뀝니다. 공지와 일정은 서버에서 `python -m app.cli`로도 넣을 수 있습니다.

---

## 7. 라이브 투어

### 7.1 `GET /api/tours/today` — 오늘 해설 일정

화면: T-30

```json
{
  "date": "2026-10-21",
  "tours": [
    { "time": "10:00", "status": "ended", "sessionCode": null },
    { "time": "14:00", "status": "live", "sessionCode": "GB-1042" },
    { "time": "15:00", "status": "upcoming", "sessionCode": null }
  ]
}
```

- `status`: 연결된 세션이 `live`·`ended`면 그 상태, 아니면 시작 시각 + 해설 길이(기본 60분)가 지났으면 `ended`, 아니면 `upcoming`
- `sessionCode`: `live`일 때만 있음
- 일정 입력: 운영자 API (§6.8)

### 7.2 `POST /api/sessions` — 세션 만들기

화면: G-01

**요청**

| 필드 | 타입 | 필수 | 설명 |
| --- | --- | --- | --- |
| `title` | string | X | 투어 제목, 100자 이하 |
| `consent` | boolean | O | 음성 미저장 동의. `true`가 아니면 400 |
| `guideName` | string | X | T-31 헤더 표시용 (예: "Guide Kim"), 40자 이하 |
| `accessCode` | string | 조건부 | 접근 코드(운영자 발급 코드 또는 `GUIDE_ACCESS_CODE`)가 있으면 필수, 다르면 403. 1회용 초대 코드(`gi_...`, §6.5)도 받음 |
| `tourTime` | string | X | `HH:MM`. 오늘 해설 일정(T-30)의 그 시각에 이 세션을 연결. 지금 G-01 화면은 이 값을 보내지 않음 |

**응답 201**

```json
{
  "code": "GB-1042",
  "joinUrl": "https://gunggeum.kr/live/GB-1042",
  "guideToken": "…",
  "sourceLang": "ko",
  "startedAt": "2026-10-21T14:00:00+09:00"
}
```

- `code`: `GB-1000` ~ `GB-9999` 중 겹치지 않게 뽑음
- `joinUrl`을 G-02 QR에 담아 폰 기본 카메라로도 T-31에 바로 들어오게 함 (`PUBLIC_BASE_URL` + `/live/{code}`)
- `guideToken`: 해설사 WebSocket·종료 요청에 쓰는 토큰. **서버에는 해시만 저장**
- 처음 상태는 `waiting`. 해설사가 소켓에 붙으면 `live`

### 7.3 `GET /api/sessions/{code}` — 세션 정보

화면: T-30·T-31 진입 전 확인

```json
{
  "code": "GB-1042",
  "title": "Gyeongbokgung highlights",
  "guideName": "Guide Kim",
  "status": "live",
  "startedAt": "2026-10-21T14:00:00+09:00",
  "micOn": true
}
```

- `status`: `waiting` \| `live` \| `ended`. 없는 코드·형식이 다른 코드는 404

### 7.4 `POST /api/sessions/{code}/end` — 세션 종료

화면: G-03 `End session`. 헤더 `Authorization: Bearer <guideToken>` (없거나 틀리면 401).

- 종료 시 모든 관람객·해설사 소켓에 `session_ended`를 보내고, 진행 중 집계(최대 참여자·언어·언급 카드)를 DB로 옮긴 뒤 Redis 상태를 지움
- 이미 끝난 세션에 다시 보내도 같은 요약을 돌려줌

**응답 200:** §7.5와 같은 요약

### 7.5 `GET /api/sessions/{code}/summary` — 세션 요약

화면: T-32. G-04는 §7.4의 종료 응답을 씁니다. 진행 중에도 호출 가능 (그 시점까지의 집계).

```json
{
  "code": "GB-1042",
  "durationSec": 3120,
  "peakParticipants": 23,
  "languages": { "en": 15, "th": 8 },
  "mentionedCards": ["b-160", "t-24"]
}
```

- `languages`: 언어별 최대 동시 참여자
- `mentionedCards`: 언급 횟수 많은 순
- 음성·자막 원문은 저장하지 않으므로 집계값과 카드 id만 돌려줌

### 7.6 WebSocket

```mermaid
sequenceDiagram
  participant G as 해설사 폰 (G-03)
  participant WS as 실시간 통역 컨테이너
  participant STT as Amazon Transcribe
  participant L as GPT-6 Luna
  participant TR as Amazon Translate
  participant R as Redis Pub/Sub
  participant T as 관람객 폰 (T-31)
  G->>WS: location (위치가 바뀔 때)
  G->>WS: 음성 PCM 조각 (0.1초마다)
  WS->>STT: 음성 스트리밍 (위치별 어휘)
  STT-->>WS: 확정된 한국어 문장
  par 동시에
    WS->>L: 문장 교정 (한도 3초)
  and
    WS->>L: 참여 언어마다 번역 (한도 2초)
  end
  WS->>R: transcript → 해설사
  opt 교정으로 문장이 바뀌었거나 Luna 번역 실패
    WS->>TR: 번역 (한도 5초)
  end
  WS->>R: subtitle (언어별 채널, 카드 링크)
  R-->>WS: subscribe
  WS-->>G: transcript (미리보기)
  WS-->>T: subtitle
```

#### `wss://{host}/ws/sessions/{code}/guide?token=<guideToken>` (G-03)

| 방향 | `type` | 내용 |
| --- | --- | --- |
| 해설사 → 서버 | (binary) | **PCM 16bit 16kHz mono 조각.** 앱은 0.1초(3,200바이트)마다 보냄. 확정된 문장만 자막이 됨 |
| 해설사 → 서버 | `location` | `{ "type": "location", "poiId": "place:heungnyemun-gate" }` 위치가 바뀔 때. 이 위치의 어휘로 받아씀 (없으면 공통 어휘) |
| 해설사 → 서버 | `mic` | `{ "type": "mic", "on": false }` → 관람객에게 S-04 |
| 해설사 → 서버 | `ping` | 30초마다 → `pong` |
| 해설사 → 서버 | `text` (개발용) | `{ "type": "text", "textKo": "…" }` STT 없이 문장 직접 입력. 서버 설정 `ALLOW_TEXT_INPUT=1`일 때만 |
| 서버 → 해설사 | `presence` | `{ "type": "presence", "participants": 23, "languages": { "en": 15, "th": 8 } }` 접속·이탈 때마다 |
| 서버 → 해설사 | `transcript` | `{ "type": "transcript", "seq": 41, "textKo": "…" }` 인식 문장 미리보기 |
| 서버 → 해설사 | `mic` · `session_ended` · `pong` | 마이크 상태 확인, 종료 알림 |
| 서버 → 해설사 | `error` | `{ "type": "error", "message": "음성 인식 연결에 실패했습니다" }` 음성 인식에 연결하지 못했을 때 (연속 실패는 한 번만) |

- `STT_PROVIDER=whisper_http`(대안, 운영에서는 쓰지 않음)로 바꾸면 발화 하나를 프레임 하나(WebM/Opus 또는 WAV)로 보내야 합니다
- 해설사 연결이 끊기면 서버가 마이크를 끈 것으로 처리 → 관람객에게 S-04

#### `wss://{host}/ws/sessions/{code}/listen?lang=en` (T-31)

| 방향 | `type` | 내용 |
| --- | --- | --- |
| 서버 → 관람객 | `mic` | 접속 직후 현재 마이크 상태, 이후 바뀔 때마다 → S-04 표시/해제 |
| 서버 → 관람객 | `subtitle` | 아래 예시 |
| 서버 → 관람객 | `gap` | `{ "type": "gap", "fromSeq": 38, "toSeq": 40 }` 재연결 중 놓친 구간 → 누락 표시 블록 |
| 서버 → 관람객 | `session_ended` | `{ "type": "session_ended" }` → T-32 이동 (이미 끝난 세션에 접속해도 바로 옴) |
| 관람객 → 서버 | `resume` | 재연결 시 `{ "type": "resume", "lastSeq": 37 }`. 놓친 게 있으면 `gap` |
| 양방향 | `ping` / `pong` | 30초 간격 (CloudFront·Nginx 유휴 끊김 방지) |

```json
{
  "type": "subtitle",
  "seq": 41,
  "timestamp": "2026-10-21T14:12:03+09:00",
  "textKo": "이곳은 근정전입니다. 월대 위에 서 보세요.",
  "text": "This is [Geunjeongjeon (Throne Hall)](card:b-160). Stand on the [Woldae (Elevated Stone Platform)](card:t-24).",
  "lang": "en",
  "cardIds": ["b-160", "t-24"]
}
```

- **놓친 자막은 다시 보내지 않고 `gap`만 보냅니다**. 자막 원문을 서버에 남기지 않기 위해서입니다
- **번역은 GPT-6 Luna가 하고, 2초를 넘기거나 실패하거나 교정으로 문장이 바뀌면 Amazon Translate로 합니다.** Translate도 5초 안에 안 되면 한국어 원문을 보냅니다. 이때 `lang`은 `"ko"`이고 `text`는 한국어입니다 (공지와 같은 규칙). Translate가 실패한 언어는 30초 동안 바로 한국어로 보낸 뒤 다시 번역을 시도합니다
- 성능 목표: 해설사 발화 끝부터 `subtitle` 수신까지 3초 이내 (N4). 받아쓰기가 나온 뒤부터는 관람객 5,000명 시험에서 p95 한국어 0.18초, 영어 0.51초

#### 닫는 코드

| 코드 | 뜻 |
| --- | --- |
| 1000 | 세션 종료 |
| 4400 | 지원하지 않는 언어 (`lang`) |
| 4401 | 가이드 토큰 없음·틀림 |
| 4404 | 없는 세션 |
| 4410 | 이미 끝난 세션 (해설사) |
| 1013 | 서버 일시 장애 (Redis 재시작 등). 잠시 뒤 다시 연결 |

---

## 8. 화면 ↔ API 대응표

| 화면 | 호출 | 비고 |
| --- | --- | --- |
| T-10 지도 | S3 `servermap/`, `GET /api/notices` | 공지만 서버 호출 |
| T-11 전각 목록 | S3 `visit/data/pois.json`, `GET /api/card` |  |
| T-12 전각 상세 | `GET /api/card`, `audio/`, `route.mjs routeTo` |  |
| T-13 도착 알림 | `judge.mjs` `audio` 이벤트 |  |
| T-14, T-15 | `POST /api/course` | 6~15초 로딩 |
| T-16 길안내 | `route.mjs fitCourse`, `routeTo`, `judge.mjs` `stamp` |  |
| T-20~T-22 카메라 | `camera/` 모델, `GET /api/card` | 사진은 서버로 보내지 않음 |
| T-30 로비 | `GET /api/tours/today`, `GET /api/sessions/{code}` |  |
| T-31 실시간 자막 | `GET /api/sessions/{code}`, WS `listen` |  |
| T-32 해설 종료 | `GET /api/sessions/{code}/summary` |  |
| T-41 / T-42 | `POST /api/ask` (`action: null`) | 2~9초 로딩 |
| T-43 길 묻기 | `POST /api/ask` → `route.mjs routeTo` |  |
| T-44 편의시설 | `POST /api/ask` → `route.mjs nearestAmenities` |  |
| T-50 공지 | `GET /api/notices` |  |
| T-51 여권 | `judge.saved()`, `GET /api/card`, `POST /api/stats/visits` |  |
| G-01 | `POST /api/sessions` |  |
| G-02 | 없음 | 세션 만들기 응답을 씀 |
| G-03 | WS `guide`, `POST /api/sessions/{code}/end` |  |
| G-04 | 없음 | 종료 응답을 씀 |
| PNC | `GET /api/card` | 하루 캐시 |
| S-06 | 모든 API의 429 |  |
| T-60~T-65A 한복 (시연) | 없음 | 앱 안의 예시 데이터 |
