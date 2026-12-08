"""Redis 구독을 realtime 프로세스 하나에 연결 1개로 모음.

전에는 관람객·해설사 소켓마다 Redis 구독 연결을 하나씩 열었음 → 관람객 2,000명이면 Redis 연결 2,000개.
  - Redis: 연결마다 버퍼가 붙어 세션 종료 순간(session_ended 를 모두에게 보낼 때) 64MB 한도를 넘김 (12/2 극단 시험 B3)
  - realtime: 연결 객체·버퍼가 관람객 수만큼 늘어남
이제 채널마다 이 프로세스 안의 받는 쪽(asyncio.Queue) 목록만 두고, Redis 에는 채널당 SUBSCRIBE 한 번만 함.
마지막 받는 쪽이 나가면 그 채널은 UNSUBSCRIBE."""
import asyncio
import logging
from contextlib import suppress

from redis.exceptions import ConnectionError as RedisConnectionError, RedisError

log = logging.getLogger('gunggeum.live')

QUEUE_MAX = 200  # 소켓 하나가 못 따라올 때 쌓아 둘 메시지 수 (자막 1문장 = 메시지 1개)


class Lagged(RedisConnectionError):
    """받는 쪽이 너무 느려 대기열이 넘침 → 소켓을 1013 으로 닫음 (앱이 다시 연결해 resume 하면 놓친 구간은 gap 으로 받음)"""


class Broken(RedisConnectionError):
    """공용 구독 연결이 끊김 → 이 구독을 쓰던 소켓을 모두 1013 으로 닫음"""


_LAGGED, _BROKEN = object(), object()


class Hub:
    def __init__(self, r):
        self.r = r
        self.pubsub = None
        self.queues: dict[str, set[asyncio.Queue]] = {}
        self.lock = asyncio.Lock()
        self.task: asyncio.Task | None = None

    async def subscribe(self, *channels: str) -> asyncio.Queue:
        """채널들을 받는 대기열 하나를 돌려줌. Redis 오류면 RedisError (아무것도 등록하지 않음)"""
        q: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_MAX)
        async with self.lock:
            if self.pubsub is None:
                self.pubsub = self.r.pubsub()
            new = [c for c in channels if c not in self.queues]
            if new:
                await self.pubsub.subscribe(*new)
            for c in channels:
                self.queues.setdefault(c, set()).add(q)
            if self.task is None or self.task.done():
                self.task = asyncio.create_task(self._run(self.pubsub))
        return q

    async def unsubscribe(self, q: asyncio.Queue, *channels: str) -> None:
        async with self.lock:
            gone = []
            for c in channels:
                qs = self.queues.get(c)
                if qs is None:
                    continue
                qs.discard(q)
                if not qs:
                    del self.queues[c]
                    gone.append(c)
            if gone and self.pubsub is not None and self.pubsub.connection is not None:
                await self.pubsub.unsubscribe(*gone)

    @staticmethod
    async def get(q: asyncio.Queue) -> str:
        """대기열에서 다음 메시지. 넘쳤거나 구독 연결이 끊겼으면 예외 (RedisError 계열 → 소켓 1013)"""
        data = await q.get()
        if data is _LAGGED:
            raise Lagged('관람객 소켓이 자막을 못 따라감')
        if data is _BROKEN:
            raise Broken('Redis 구독 연결이 끊김')
        return data

    @staticmethod
    def _put(q: asyncio.Queue, data) -> None:
        try:
            q.put_nowait(data)
        except asyncio.QueueFull:  # 비우고 신호만 남김 → 그 소켓은 닫히고 다시 연결
            while not q.empty():
                q.get_nowait()
            q.put_nowait(_LAGGED if data is not _BROKEN else _BROKEN)

    async def _run(self, pubsub) -> None:
        try:
            while True:
                m = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                if m is None or m.get('type') != 'message':
                    continue
                for q in list(self.queues.get(m['channel'], ())):
                    self._put(q, m['data'])
        except asyncio.CancelledError:
            raise
        except (RedisError, OSError) as e:
            log.warning('Redis 구독 연결 끊김 → 구독 중인 소켓을 닫음: %r', e)
            async with self.lock:
                broken, self.queues = self.queues, {}
                if self.pubsub is pubsub:
                    self.pubsub = None  # 다음 subscribe 가 새 연결로 다시 시작
            for q in {q for qs in broken.values() for q in qs}:
                self._put(q, _BROKEN)
            with suppress(Exception):
                await pubsub.aclose()

    async def aclose(self) -> None:
        if self.task is not None:
            self.task.cancel()
            with suppress(BaseException):
                await self.task
        if self.pubsub is not None:
            with suppress(Exception):
                await self.pubsub.aclose()
