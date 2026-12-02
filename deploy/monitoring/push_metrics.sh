#!/usr/bin/env bash
# 1분마다 CloudWatch(네임스페이스 Gunggeum)로 서버 지표를 보냄. systemd 타이머 gunggeum-metrics.timer 가 실행.
#   두 서버 공통: MemoryUsedPercent, DiskUsedPercent (차원 InstanceId)
#   기본 DB 가 있는 서버만: StreamingReplicas(복제 중인 대기 DB 수), ReplicationLagBytes(대기 DB 가 못 따라온 WAL 바이트)
#   권한: 서버 역할에 iam-put-metrics.json (cloudwatch:PutMetricData, Gunggeum 네임스페이스만)
set -uo pipefail
region="${AWS_REGION:-ap-northeast-2}"
tok=$(curl -s -m 2 -X PUT http://169.254.169.254/latest/api/token -H 'X-aws-ec2-metadata-token-ttl-seconds: 60')
iid=$(curl -s -m 2 -H "X-aws-ec2-metadata-token: $tok" http://169.254.169.254/latest/meta-data/instance-id)
[ -n "$iid" ] || { echo "인스턴스 id 를 못 읽음" >&2; exit 1; }

mem=$(free | awk '/^Mem:/{printf "%.1f", ($2-$7)*100/$2}')   # available 을 뺀 사용률
disk=$(df --output=pcent / | tail -1 | tr -dc '0-9')
dim="Dimensions=[{Name=InstanceId,Value=$iid}]"
data=("MetricName=MemoryUsedPercent,$dim,Value=$mem,Unit=Percent"
      "MetricName=DiskUsedPercent,$dim,Value=$disk,Unit=Percent")

db=$(docker ps --filter label=com.docker.compose.service=db --format '{{.Names}}' 2>/dev/null | head -1)
if [ -n "$db" ] && [ "$(docker exec "$db" psql -U postgres -tAc 'select pg_is_in_recovery()' 2>/dev/null)" = f ]; then
  # 기본 DB: 승격 전 대기 DB 서버에서는 pg_is_in_recovery()=t 라 건너뜀
  read -r n lag < <(docker exec "$db" psql -U postgres -tA -F ' ' -c \
    "select count(*) filter (where state = 'streaming'),
            coalesce(max(pg_wal_lsn_diff(pg_current_wal_lsn(), replay_lsn)), 0)::bigint
       from pg_stat_replication")
  data+=("MetricName=StreamingReplicas,Value=${n:-0},Unit=Count"
         "MetricName=ReplicationLagBytes,Value=${lag:-0},Unit=Bytes")
fi

aws cloudwatch put-metric-data --region "$region" --namespace Gunggeum --metric-data "${data[@]}"
