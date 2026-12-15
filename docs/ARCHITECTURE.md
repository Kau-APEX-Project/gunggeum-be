# 宮今 백엔드 아키텍처 (최종)

- 작성: 김병진 (BE) · 2026-12-16
- 자세한 내용은 [`notion/06_서비스_아키텍처_최종.md`](notion/06_서비스_아키텍처_최종.md) 에 있습니다. 이 파일은 리포를 처음 보는 사람을 위한 요약입니다.
- 예전 v0.2(집 STT 서버 Whisper 기준) 내용은 git 기록에 남아 있습니다.

## 1. 구성도

![학기 중 구현 아키텍처 (최종)](diagrams/architecture-final.png)

원본: [`diagrams/architecture-final.drawio`](diagrams/architecture-final.drawio) (draw.io 로 열어 수정). 다시 만들기: `python3 docs/diagrams/build_architecture.py`

```mermaid
flowchart LR
  P["폰 (PWA)"] --> CF1["CloudFront gunggeum.kr"] --> S3["S3: 앱 · 지도 · 사진 · 해설 음성"]
  P --> CF2["CloudFront (API)"] --> N["EC2 c7g.large (Private subnet): Nginx"]
  N --> API["api (REST)"] --> DB[("PostgreSQL + pgvector")]
  N --> RT["realtime (WebSocket)"] --> R[("Redis")]
  API --> R
  API --> X1["OpenAI GPT-6 Luna · Bedrock Titan 임베딩"]
  RT --> X2["Amazon Transcribe · GPT-6 Luna · Amazon Translate"]
  DB -. 스트리밍 복제 .-> SB[("대기 DB (다른 가용 영역)")]
  DB -. 매일 04:00 .-> BK["S3 백업"]
```

## 2. 지금 운영 구성 (2026-12-16)

| 항목 | 내용 |
|---|---|
| 리전 | AWS 서울(ap-northeast-2), 가용 영역 2개 |
| 관람객 앱 | `https://gunggeum.kr` → CloudFront → S3 (FE 빌드, 지도·판정 데이터, 사진, 해설 음성) |
| API | 별도 CloudFront → VPC 오리진 → 앱 서버 (공인 IP 없음, 들어오는 길은 CloudFront뿐) |
| 앱 서버 | EC2 **c7g.large** 1대, Docker Compose 5개 (nginx · api · realtime · db · redis) |
| 나가는 길 | NAT 인스턴스 t4g.nano, S3 게이트웨이 엔드포인트 |
| DB | 기본 DB(앱 서버 컨테이너) + 대기 DB(t4g.micro, 다른 가용 영역, 스트리밍 복제, 수동 승격) + 매일 S3 백업(30일) |
| 질의응답·코스 | OpenAI GPT-6 Luna + Bedrock Titan 임베딩(1024차원), AI 팀 로직(`api/vendor/gunggeum_server`) |
| 실시간 통역 | Amazon Transcribe 스트리밍(위치별 사용자 지정 어휘) → GPT-6 Luna 교정·번역(2초 넘으면 Amazon Translate) → Redis Pub/Sub(프로세스당 구독 1개) → 관람객 |
| 서버 접속 · 배포 | SSH 없이 SSM. GitHub Actions → OIDC 역할 → SSM 명령으로 배포(`deploy/app`) |
| 감시 | CloudWatch 알람 12개(`deploy/monitoring`), AWS Budgets 월 $40 알림 |

## 3. 제안서 대비 바뀐 것 (요약)

| 항목 | 제안서 | 최종 |
|---|---|---|
| 질의응답 LLM | Bedrock (Claude) | OpenAI GPT-6 Luna (임베딩만 Bedrock Titan) |
| 실시간 STT | Transcribe | 집 장비 Whisper 검토 후 **Amazon Transcribe 로 확정**(2026-10-27) |
| 자막 번역 | Translate | GPT-6 Luna, 늦거나 실패하면 Translate |
| 지원 언어 | 영어 + 2차 언어 | 영어 · 태국어 (+ 한국어) |
| 서버 위치 | Public subnet | Private subnet + NAT 인스턴스 + CloudFront VPC 오리진 |
| DB | 1개 | 기본 + 대기 DB + 매일 S3 백업 |
| 앱 서버 | t4g 계열 | c7g.large (5,000명 부하 비교 시험 결과, 2026-12-16 전환) |

비용, 목표 운영 아키텍처, 전환 계획, 검증 항목은 [최종 아키텍처 문서](notion/06_서비스_아키텍처_최종.md) 6.2~6.7 을 보세요.
