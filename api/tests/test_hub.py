"""공용 Redis 구독(app/live/hub.py): 관람객이 몇 명이든 Redis 구독 연결은 1개, 느린 소켓·끊긴 구독은 1013 대상 예외"""
import asyncio

import fakeredis
import pytest
from redis.exceptions import RedisError

from app.live.hub import QUEUE_MAX, Broken, Hub, Lagged


def run(coro):
    return asyncio.run(coro)


async def settle():
    for _ in range(20):
        await asyncio.sleep(0.01)


def test_many_receivers_share_one_subscription():
    async def main():
        r = fakeredis.FakeAsyncRedis(decode_responses=True)
        hub = Hub(r)
        qs = [await hub.subscribe('s:sub:en', 's:ctl') for _ in range(50)]
        assert (await r.pubsub_numsub('s:sub:en')) == [('s:sub:en', 1)]  # 50명이어도 Redis 구독자는 1
        await r.publish('s:sub:en', 'hello')
        await settle()
        assert [await asyncio.wait_for(Hub.get(q), 1) for q in qs] == ['hello'] * 50
        for q in qs[:-1]:
            await hub.unsubscribe(q, 's:sub:en', 's:ctl')
        assert (await r.pubsub_numsub('s:sub:en')) == [('s:sub:en', 1)]  # 한 명 남음
        await hub.unsubscribe(qs[-1], 's:sub:en', 's:ctl')
        assert (await r.pubsub_numsub('s:sub:en')) == [('s:sub:en', 0)]  # 마지막이 나가면 구독 해제
        assert hub.queues == {}
        await hub.aclose()
    run(main())


def test_only_matching_channel_is_delivered():
    async def main():
        r = fakeredis.FakeAsyncRedis(decode_responses=True)
        hub = Hub(r)
        en, th = await hub.subscribe('s:sub:en', 's:ctl'), await hub.subscribe('s:sub:th', 's:ctl')
        await r.publish('s:sub:th', 'th-only')
        await r.publish('s:ctl', 'both')
        await settle()
        assert [en.get_nowait()] == ['both']
        assert [th.get_nowait(), th.get_nowait()] == ['th-only', 'both']
        await hub.aclose()
    run(main())


def test_slow_receiver_gets_lagged():
    async def main():
        r = fakeredis.FakeAsyncRedis(decode_responses=True)
        hub = Hub(r)
        q = await hub.subscribe('s:sub:en')
        for i in range(QUEUE_MAX + 5):
            await r.publish('s:sub:en', str(i))
        await settle()
        with pytest.raises(Lagged):  # RedisError 계열 → routes 가 1013 으로 닫음
            await asyncio.wait_for(Hub.get(q), 1)
        await hub.aclose()
    run(main())


def test_broken_subscription_wakes_everyone_and_recovers():
    async def main():
        r = fakeredis.FakeAsyncRedis(decode_responses=True)
        hub = Hub(r)
        q1, q2 = await hub.subscribe('a'), await hub.subscribe('b')

        async def boom(**kw):
            raise RedisError('끊김')
        hub.pubsub.get_message = boom
        await settle()
        for q in (q1, q2):
            with pytest.raises(Broken):
                await asyncio.wait_for(Hub.get(q), 1)
        assert hub.queues == {} and hub.pubsub is None
        q3 = await hub.subscribe('a')  # 다음 연결은 새 구독으로 다시 시작
        await r.publish('a', 'again')
        await settle()
        assert await asyncio.wait_for(Hub.get(q3), 1) == 'again'
        await hub.aclose()
    run(main())
