# 서버 지표 · 알람 ([서비스 아키텍처](../../docs/ARCHITECTURE.md))

EC2 기본 지표에는 메모리 · 디스크가 없고, DB 는 컨테이너라 복제 상태도 안 보인다. 그래서 두 서버가 1분마다 직접 CloudWatch 로 보낸다.

| 지표 (네임스페이스 `Gunggeum`) | 어디서 | 알람 |
| --- | --- | --- |
| `StreamingReplicas` | 앱 서버 (기본 DB) | `gunggeum-db-replication-down`: 3분 연속 1 미만, 지표가 안 들어와도 울림 |
| `ReplicationLagBytes` | 앱 서버 (기본 DB) | `gunggeum-db-replication-lag`: 5분 연속 64MB 초과 |
| `MemoryUsedPercent` (InstanceId) | 앱 서버 · 대기 DB | `gunggeum-app-memory-high`, `gunggeum-db-standby-memory-high`: 5분 연속 90% 초과 |
| `DiskUsedPercent` (InstanceId) | 앱 서버 · 대기 DB | `gunggeum-app-disk-high`, `gunggeum-db-standby-disk-high`: 3분 연속 85% 초과 |

EC2 기본 지표로 거는 알람은 6개입니다. 위 6개와 합쳐 모두 12개입니다.

| 지표 (네임스페이스 `AWS/EC2`) | 알람 |
| --- | --- |
| `CPUUtilization` | `gunggeum-app-cpu-high`, `gunggeum-db-standby-cpu-high`, `gunggeum-nat-cpu-high`: 5분 평균 70% 초과가 3번 연속 |
| `StatusCheckFailed` | `gunggeum-app-status-check`, `gunggeum-db-standby-status-check`, `gunggeum-nat-status-check`: 3분 연속 실패 |

알람은 모두 SNS `gunggeum-alarms` (메일) 로 간다.

## 설치 (두 서버 모두, 처음 한 번)

서버 역할(`gunggeum-ec2-role`, `gunggeum-infra-role`)에 `iam-put-metrics.json` 을 인라인 정책 `gunggeum-put-metrics` 로 붙인 뒤:

```bash
cd /opt/gunggeum-be
install -m 755 deploy/monitoring/push_metrics.sh /usr/local/bin/gunggeum-push-metrics.sh
cp deploy/monitoring/gunggeum-metrics.service deploy/monitoring/gunggeum-metrics.timer /etc/systemd/system/
systemctl daemon-reload && systemctl enable --now gunggeum-metrics.timer
journalctl -u gunggeum-metrics.service -n 5      # 오류 없으면 됨
```

대기 DB 를 기본 DB 로 승격하면 그 서버의 `pg_is_in_recovery()` 가 `f` 가 되어 복제 지표를 그 서버가 보내기 시작한다 (새 대기 DB 를 붙이기 전까지는 복제 끊김 알람이 계속 울림).
