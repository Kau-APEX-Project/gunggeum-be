# GungGeum(宮今) ERD (최종)

- 버전: 최종 (v0.1: 2026-10-21, v0.2: 2026-10-26)
- 작성일: 2026-12-16
- 작성: Team APEX · 김병진 (BE)
- 기준: 백엔드 `gunggeum-be` develop `d08a114`, 프론트 `gunggeum-fe` main `278a902`, 운영 서버(AWS) 실제 스키마

宮今의 데이터는 네 곳에 나뉘어 있습니다. 서비스 원칙(무가입, 위치·음성 미저장)에 따라 **개인을 알 수 있는 데이터는 서버에 두지 않고** 기기에만 둡니다.

| 저장 위치 | 엔진 | 담는 것 | 상태 |
| --- | --- | --- | --- |
| ① 콘텐츠 DB | PostgreSQL + pgvector | 전각 문단 354 + 용어 231 = 문서 585개, Titan 임베딩 (질의응답·카드·코스 설명의 근거) | 운영 중 (`docs` 테이블 1개) |
| ② 정적 파일 | S3 + CloudFront (gunggeum.kr) | POI 71곳, 판정 존, 보행 길, 핀·편의시설, 사진 71장, 해설 음성 71곳 | 운영 중 |
| ③ 기기 저장소 | localStorage, sessionStorage, 서비스 워커 캐시 | 언어, 온보딩, 방문 판정 상태, 고른 코스, 해설사 세션 | 운영 중 |
| ④ 운영 DB + Redis | PostgreSQL, Redis | 라이브 세션, 해설 일정, 공지(+자동 수집 초안), 익명 집계, 해설사 접근 코드 | 운영 중 (테이블 10개 + Redis 키) |

> **표기:** PK = 기본 키, FK = 외래 키, UK = 고유 키. 점선 관계(`..`)는 서로 다른 저장 위치 사이의 논리적 참조로, DB 제약은 걸지 않습니다. 본문의 **[최종]** 은 v0.2 이후 바뀐 곳입니다.

## 0. 변경 이력

| 버전 | 날짜 | 내용 |
| --- | --- | --- |
| v0.1 | 2026-10-21 | 초안. ①은 `/api/card` 응답으로 역설계, ④는 설계 초안 |
| v0.2 | 2026-10-26 | ① 실제 DB 구조(`docs` 1테이블)로 교체. ③ 정적 파일명 확정. ④ 구현된 스키마로 교체 |
| 최종 | 2026-12-16 | ④ 테이블 7 → **10개**: 공지 자동 수집 `notice_draft`·`notice_collect`, 해설사 접근 코드 `guide_access` 추가. `notice`·`tour_schedule`에 입력자(`created_by`)·입력 시각 추가. Redis 1회용 초대 코드 키 추가. ③ 실제 FE 저장 키로 교체. 확인 필요 E1~E8 정리 |

---

## 1. 전체 관계도

```mermaid
erDiagram
    DOCS_BUILDING ||..o{ POI : "meta.serial = serial"
    DOCS_TERM }o..o{ DOCS_BUILDING : "meta.buildings"
    POI ||--|{ ZONE : "zoneIds"
    POI }o..o{ PATH_NODE : "approachNodes"
    PATH_NODE ||--o{ PATH_EDGE : "from / to"
    PIN }o..|| PATH_NODE : "가까운 노드"
    POI ||..o{ DEVICE_VISIT : "기기 저장"
    POI ||..o{ VISIT_STAT : "익명 집계"
    LIVE_SESSION ||--o{ SESSION_LANGUAGE : "참여 언어"
    LIVE_SESSION ||--o{ SESSION_CARD_MENTION : "언급 카드"
    TOUR_SCHEDULE }o..o| LIVE_SESSION : "session_code"
    NOTICE ||--o{ NOTICE_TRANSLATION : "언어별"
    NOTICE_DRAFT }o..o| NOTICE : "승인 시 notice_id"
    GUIDE_ACCESS ||..o{ LIVE_SESSION : "세션 생성 때 코드 검사"
```

---

## 2. 콘텐츠 DB (운영 중)

질의응답(`POST /api/ask`), 카드(`GET /api/card`), 코스 설명(`POST /api/course`)이 읽는 데이터입니다. 쓰기는 AI 담당의 문서 빌드 배치(`build_db.py` → `docs.sql.gz`)만 합니다. 빌드마다 테이블을 지우고 전부 새로 넣습니다 (Titan 비용 1회 약 3원). 운영 서버에서 585건 확인(2026-12-16).

### 2.1 `docs` 테이블

문서마다 한 행이고 나머지는 JSON 메타데이터입니다 (팀 로직 `pg.py`).

```mermaid
erDiagram
    DOCS {
        int pos "넣은 순서"
        text id PK "b-serial-n (전각 문단) / t-no (용어)"
        text document "본문 (한국어). 전각 문단은 앞에 [이름 | 영문 | 태국어]"
        jsonb meta "아래 표"
        vector embedding "Bedrock Titan v2, 1024차원, 정규화"
    }
```

| 컬럼 | 타입 | 설명 |
| --- | --- | --- |
| pos | int | 넣은 순서. 카드 `text`는 이 순서로 문단을 합침 |
| id | text, PK | 전각 문단 `b-<serial>-<n>` (예 `b-151-0`), 용어 `t-<no>` |
| document | text | 한국어 본문 (국가유산청 설명문 기반) |
| meta | jsonb | 아래 표 |
| embedding | vector(1024) | 한국어 `document`의 Titan v2 임베딩. 인덱스 없음 (585건 전체 비교 0.01초 미만) |

**`meta` 키**

| 키 | 전각 문단 | 용어 | 설명 |
| --- | --- | --- | --- |
| `type` | `building` | `term` | 카드 종류 |
| `serial` | O |  | 전각 번호 (151~227, 71곳). 카드 id `b-<serial>`, 사진 `photos/<serial>.jpg`, `pois.json`의 `serial`과 같음 |
| `no` |  | O | 용어 번호. 카드 id `t-<no>` |
| `name`, `name_en`, `name_th` | O | O | 이름. 영·태는 `음역 (짧은 뜻)` (예 `Geunjeongjeon (Throne Hall)`) |
| `text_en`, `text_th` | O | O | 영어·태국어 번역 |
| `nameId` | O |  | `pois.json`의 id (예 `place:gwanghwamun-gate`) |
| `group` | O |  | 권역 (코스 설계에서 묶음 단위) |
| `lat`, `lng` | O |  | 좌표 |
| `photo_license`, `photo_source` | O |  | 사진 라이선스·출처 |
| `category` |  | O | 용어 분류 (예 `궁궐 공간·기능`) |
| `buildings` |  | O | 이 용어가 나오는 전각 (예 `"159 근정전 조정, 160 근정전"`) |
| `priority`, `references` |  | O | 용어 중요도, 참고 자료 |

**검색**

- 벡터: pgvector L2 거리 (`embedding <-> 질문 벡터`)
- 키워드: 서버 메모리의 BM25 (한국어 2글자 조각, k1 1.5 · b 0.75)
- 검색은 한국어로만 함. 외국어 질문은 서버가 한국어로 옮긴 뒤 검색
- 질문 임베딩은 Bedrock Titan 호출 한도(서울 분당 60회)를 따름. 넘으면 503과 안내 문구

**카드 만들기 (`GET /api/card`)**

- 전각: `meta.type = building AND meta.serial = <serial>`인 문단을 `pos` 순으로 합침
- 용어: `meta.type = term AND meta.no = <no>` 한 행

### 2.2 정규화하지 않은 이유

문서 관리 화면이 없고 AI 빌드 배치가 통째로 다시 만들기 때문에, `building`·`building_paragraph`·`term`으로 나누지 않고 `docs` 한 테이블을 씁니다. 문서가 수만 건이 되거나 관리 화면이 생기면 나눕니다.

| 나눈다면 | 지금 `docs`에서 |
| --- | --- |
| `building.serial` · `name*` · `photo*` | 전각 문단 `meta`의 같은 키 (문단마다 반복) |
| `building_paragraph.text` · `text_en/th` · `embedding` | 전각 문단 행의 `document` · `meta.text_en/th` · `embedding` |
| `term.*` | 용어 행 |
| `term.building_serial` | `meta.buildings` (문자열, 여러 전각) |
| `v_card` 뷰 | 팀 로직 `cards.card()` |

---

## 3. 정적 파일 (운영 중)

S3에 파일로 있고 폰이 받아서 씁니다(gunggeum.kr CloudFront). DB 테이블은 아니지만 `judge.mjs`·`route.mjs`가 기대하는 구조라 같은 방식으로 정리합니다.

```mermaid
erDiagram
    POI ||--|{ ZONE : "zoneIds"
    POI }o--o{ PATH_NODE : "approachNodes"
    PATH_NODE ||--o{ PATH_EDGE : "from"
    PATH_NODE ||--o{ PATH_EDGE : "to"
    PIN }o--|| PATH_NODE : "snap"

    POI {
        string id PK "place:gwanghwamun-gate"
        int serial "docs meta.serial (71곳 모두 있음)"
        string name
        string category "gate, hall"
        string group "권역"
        point pin
        string_array zoneIds
        string_array approachNodes
    }
    ZONE {
        string id PK
        string poi_id FK
        string kind "마당, 띠, 문"
        polygon geometry
    }
    PATH_NODE {
        string id PK "OSM 노드 id"
        point coord
    }
    PATH_EDGE {
        string from FK
        string to FK
        float length_m "다익스트라 가중치"
    }
    PIN {
        string category "gate, hall, event, water, restroom, bench"
        string name_ko_en_th
        point pin
    }
```

| 엔터티 | 파일 | 건수 | 비고 |
| --- | --- | --- | --- |
| POI | `visit/data/pois.json` | 71 | 판정·길찾기 대상. 모두 `serial`이 있어 카드 id로 바꿀 수 있음 |
| ZONE | `visit/data/zones.geojson` | 48 | 판정 존. 위요공간 13 · 측지 버퍼 17 · 출입문 원형 18 |
| PATH_NODE, PATH_EDGE | `servermap/data/paths.geojson` | — | 보행 길. 폰이 노드·간선으로 바꿈 |
| PIN (편의시설 포함) | `servermap/data/pins.geojson` | — | `category`: gate · hall · event · water · restroom · bench, `name:ko/en/th` |
| 장소 | `servermap/data/places.geojson` | — | 자연 지점 등. 코스의 `nature:<이름>` |
| 사진 | `photos/<serial>.jpg` | 71 | 1280px |
| 해설 음성 | `audio/<serial>.mp4` + `_timestamps.json` | 71 | 영어 오디오 가이드, 한 곳에 7초 머물면 재생 |

**id 체계**

| 쓰는 곳 | 형식 | 예 |
| --- | --- | --- |
| 카드 (`/api/card`, 답변·자막 링크) | `b-<serial>`, `t-<no>` | `b-160`, `t-24` |
| POI (`pois.json`, 길 묻기 `action.to`, 코스, 방문 판정, 방문 집계, 해설사 `location`, 질문·코스의 `here`·`nearest`) | `pois.json`의 `id` | `place:gyeonghoeru-pavilion` |
| 코스 자연 지점 | `nature:<이름>` | `nature:향원지` |

---

## 4. 기기 저장소 (운영 중) **[최종]**

서버로 보내지 않는 데이터입니다. v0.2의 "제안" 키를 실제 FE 구현으로 바꿨습니다.

```mermaid
erDiagram
    DEVICE_SETTINGS ||--o| DEVICE_VISIT : "같은 기기"
    DEVICE_SETTINGS ||--o| DEVICE_COURSE : "같은 기기"
    DEVICE_SETTINGS ||--o| GUIDE_SESSION : "해설사 기기"

    DEVICE_SETTINGS {
        string lang "gunggeum.lang (en, th, ko)"
        string onboarded "gunggeum.onboarded"
    }
    DEVICE_VISIT {
        string_array visited "스탬프 받은 POI id"
        json lastAudio "POI id → 마지막 해설 알림 시각"
    }
    DEVICE_COURSE {
        int v "1"
        int at "저장 시각, 12시간 지나면 버림"
        json plan "고른 코스"
    }
    GUIDE_SESSION {
        string code
        string joinUrl
        string guideToken "탭 닫으면 사라짐"
        string title
        string startedAt
    }
```

| 키 | 저장소 | 내용 |
| --- | --- | --- |
| `gunggeum.lang` | localStorage | 언어 (en · th · ko) |
| `gunggeum.onboarded` | localStorage | 온보딩을 봤는지 |
| `gunggeum.visit` | localStorage | `judge.saved()` → `{ visited: [poiId], lastAudio: { poiId: t } }`. 앱을 껐다 켜도 스탬프 유지 |
| `gunggeum.course` | localStorage | 고른 코스 `{ v: 1, at, plan }`. 12시간 지나면 버림 |
| `gunggeum.guideSession` | sessionStorage | 해설사 세션(코드·참여 주소·가이드 토큰). 토큰은 주소에 넣지 않고 탭을 닫으면 사라지게 함 |
| `gg.guideInvite` | sessionStorage | 1회용 초대 QR로 들어왔을 때의 초대 코드. 세션 만들기 화면에 미리 채움 |
| `gunggeum.mockGps`, `gunggeum.mockGpsPanel` | localStorage | 개발·시연용 모의 GPS 켬/끔과 위치 |
| 앱 파일 | 서비스 워커 캐시 (Workbox) | 앱 화면 파일, 글꼴(1년) |

- 위치 좌표는 기기 메모리에서만 쓰고 저장하지 않습니다. 서버에는 질문·코스를 보낼 때만 "지금 가장 가까운 장소 id"를 보냅니다.

---

## 5. 운영 DB + Redis (운영 중) **[최종]**

공지(T-50), 라이브 투어(T-30~T-32, G-01~G-04), 익명 집계, 해설사 접근 코드를 위한 테이블입니다. 콘텐츠 DB와 같은 PostgreSQL 안에 있고, 서버가 처음 요청을 받을 때 자동으로 만듭니다 (`create table if not exists`, 컬럼 추가는 `add column if not exists`). 기본 DB는 다른 가용 영역의 대기 DB로 실시간 복제되고, 매일 S3에 백업됩니다. 음성·자막 원문과 개인 식별 정보는 저장하지 않습니다.

```mermaid
erDiagram
    NOTICE ||--o{ NOTICE_TRANSLATION : "lang"
    NOTICE_DRAFT }o--o| NOTICE : "notice_id"
    TOUR_SCHEDULE }o--o| LIVE_SESSION : "session_code"
    LIVE_SESSION ||--o{ SESSION_LANGUAGE : "참여 언어"
    LIVE_SESSION ||--o{ SESSION_CARD_MENTION : "언급 카드"

    NOTICE {
        text id PK "n-20261021-01"
        text type "tour_cancelled, weather, event_change"
        text title "한국어 원문"
        text body "한국어 원문"
        text source_url UK "nullable"
        timestamptz published_at
        timestamptz collected_at
        text created_by "X-Admin-Name"
    }
    NOTICE_TRANSLATION {
        text notice_id PK,FK
        text lang PK "en, th"
        text title
        text body
    }
    NOTICE_DRAFT {
        text id PK "사이트 글 번호"
        text title
        date notice_date
        text source_url UK
        text status "pending, approved, rejected"
        text notice_id FK "승인 시"
        timestamptz collected_at
        text decided_by
        timestamptz decided_at
    }
    NOTICE_COLLECT {
        int id PK "항상 1"
        timestamptz last_ok_at
        text last_error
        timestamptz last_error_at
    }
    TOUR_SCHEDULE {
        serial id PK
        date tour_date UK
        time start_time UK
        int duration_min "기본 60"
        text session_code FK "nullable"
        text created_by
        timestamptz created_at
    }
    LIVE_SESSION {
        text code PK "GB-1042"
        text title
        text guide_name
        text guide_token_hash "토큰 원문은 저장 안 함"
        boolean consent "음성 미저장 동의"
        text source_lang "ko"
        text status "waiting, live, ended"
        timestamptz started_at
        timestamptz ended_at
        int peak_participants
    }
    SESSION_LANGUAGE {
        text session_code PK,FK
        text lang PK
        int peak_count
    }
    SESSION_CARD_MENTION {
        text session_code PK,FK
        text card_id PK "b-serial, t-no"
        int count
    }
    VISIT_STAT {
        date stat_date PK
        text poi_id PK
        text lang PK "en, th, ko"
        text event PK "audio, stamp"
        int count
    }
    GUIDE_ACCESS {
        int id PK "항상 1"
        text code_hash "scrypt 해시"
        timestamptz updated_at
        text updated_by
    }
```

### 5.1 테이블 요약

| 테이블 | 화면 | 쓰는 쪽 | v0.2 대비 |
| --- | --- | --- | --- |
| notice | T-50, T-10 배너 | 운영자 API `POST /api/admin/notices`, 자동 수집 초안 승인 | **[최종]** `created_by` 추가 (입력자 `X-Admin-Name`) |
| notice_translation | T-50 | 같은 API (자동 번역 또는 운영자가 확인한 영·태 문장) | 같음 |
| notice_draft **[최종 추가]** | (운영자) | 공지 자동 수집기 `app.cli collect` (1시간마다). 궁능유적본부 경복궁 공지의 제목·날짜·링크만 저장 | 승인 전에는 관람객에게 안 보임. 본문은 가져오지 않음 |
| notice_collect **[최종 추가]** | (운영자) | 자동 수집기 | 마지막 성공·오류 시각 한 줄 |
| tour_schedule | T-30 | 운영자 API `POST /api/admin/tours` | **[최종]** `created_by`·`created_at` 추가 |
| live_session | G-01~G-04, T-31 | `POST /api/sessions`, 해설사 소켓 연결(→ live), 종료 API | 같음 |
| session_language | G-04, 운영 리포트 | 세션 종료 시 Redis 최대 동시 인원을 옮김 | 같음 |
| session_card_mention | T-32 | 세션 종료 시 | 같음 (자막 원문 대신 카드 id만) |
| visit_stat | 운영 리포트 | `POST /api/stats/visits` (날짜 ±1일만) | 언어에 `ko` 포함. 조회는 `GET /api/admin/stats/visits` (CSV 가능) |
| guide_access **[최종 추가]** | G-01 | 운영자 API `POST /api/admin/guide-access-code/rotate` | 해설사 접근 코드(해시만). 없으면 서버 `.env`의 `GUIDE_ACCESS_CODE` 사용 |

### 5.2 Redis (세션 진행 중에만 사용)

| 키 | 타입 | 내용 | 수명 |
| --- | --- | --- | --- |
| `session:{code}` | hash | status, micOn, startedAt, guideName, location (해설사 현재 위치 POI id → STT 위치별 어휘) | 세션 종료 + 1시간 |
| `session:{code}:listeners` | hash | 연결 id → lang | 세션 종료 시 삭제 |
| `session:{code}:peak` | hash | 언어 → 최대 동시 인원, `_total` → 전체 최대 | 종료 시 DB로 옮기고 삭제 |
| `session:{code}:cards` | hash | 카드 id → 언급 횟수 | 종료 시 DB로 옮기고 삭제 |
| `session:{code}:seq` | string (INCR) | 자막 순번 | 세션 종료 시 삭제 |
| `session:{code}:sub:{lang}` | Pub/Sub 채널 | 언어별 자막 → 관람객 | — |
| `session:{code}:ctl` | Pub/Sub 채널 | 마이크 상태, 세션 종료 → 관람객·해설사 | — |
| `session:{code}:guide` | Pub/Sub 채널 | 참여 현황, 인식 문장 미리보기 → 해설사 | — |
| `guide_invite:{sha256(코드)}` **[최종 추가]** | string | 1회용 해설사 초대 코드(QR). 값은 발급한 운영자 이름. 세션을 만들 때 `GETDEL`로 한 번만 쓰이고, 세션 저장에 실패하면 되돌림 | 발급 시 정한 시간 (기본 30분, 최대 24시간) |

- 놓친 자막은 다시 보내지 않고 `gap`(순번)으로만 알립니다. 자막 문장은 채널로 흘러가기만 합니다.
- 실시간 통역 서버는 관람객마다 구독을 열지 않고, 프로세스당 구독 연결 1개로 받아 나눠 줍니다 **[최종]** (2,000명 기준 Redis 연결 2,007 → 64).
- Redis는 디스크에 저장하지 않습니다 (`--save "" --appendonly no`). 서버를 다시 켜면 진행 중 세션의 임시 값은 사라집니다.

---

## 6. 개인정보·저장 원칙 점검

| 데이터 | 저장 위치 | 서버 저장 | 근거 |
| --- | --- | --- | --- |
| 질문 원문 | — | DB에는 안 함. 팀 로직이 검색 단계를 서버 로그에 출력 (E8) | 로그 보관 기간은 운영 전 결정 |
| 위치 좌표 | 기기 메모리 | 안 함 | 서버에는 가장 가까운 장소 id만. 해설사 `location`도 POI id |
| 방문 기록 | 기기 localStorage | 안 함 (날짜·POI·언어·사건 합계만) | T-51 |
| 해설사 음성 | — | 안 함. Transcribe로 흘려보내기만 함 | G-01 동의 문구 |
| 자막 원문 | — (Pub/Sub로 흘러가기만) | 안 함 | T-32는 카드 id만 |
| 가이드 토큰 | DB | 해시만 | 세션 종료·해설사 소켓 인증. 기기에서는 sessionStorage |
| 해설사 접근 코드·초대 코드 | DB · Redis | 해시만 (접근 코드 scrypt, 초대 코드 SHA-256) | 운영자 API로 재발급 |
| 운영자 이름 | DB | 입력자 기록 (`created_by`·`decided_by`·`updated_by`) | 영문 이름, 집계 조회 API로는 내보내지 않음 |
| 카메라 사진 | — | 안 함 | 온디바이스 추론 (T-20) |

---

## 7. 확인 필요 목록

| # | 항목 | 최종 상태 |
| --- | --- | --- |
| E1 | 콘텐츠 DB 실제 구조, 임베딩 차원, 한국어 키워드 검색 | **확인** `docs` 1테이블 + jsonb meta, Titan v2 1024차원, 서버 메모리 BM25 |
| E2 | 용어 ↔ 전각 연결 | **확인** 용어 `meta.buildings` |
| E3 | 카드 id, POI id 대응 | **확정** POI id = `place:…`, `serial`로 카드 id와 연결, 71곳 모두 `serial` 있음 |
| E4 | 판정 존·보행 길·편의시설 파일 스키마 | **확정** §3 파일명, 세부 속성은 AI 리포 원본 기준 |
| E5 | 여권에 방문 날짜 표시 (`visitedAt`) | **현재 구현** 날짜 없이 스탬프 받은 장소 id만 기기에 남김 |
| E6 | 해설 일정·공지 입력 주체 | **해소** 운영자 API(`/api/admin/tours`·`notices`), 공지는 자동 수집 초안 → 운영자 승인 |
| E7 | 자막 재전송 버퍼와 동의 문구 | **해소** 버퍼를 두지 않음 → "NOT stored"와 맞음 |
| E8 | 질문 로그 보관 | **현재 구현** 팀 로직(`ask.py`, `SHOW_STAGES = True`)이 질문마다 검색 단계 결과를 서버 컨테이너 로그에 출력함. DB에는 저장하지 않음 |
