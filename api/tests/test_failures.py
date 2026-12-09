"""장애 중 응답 (이슈 #33): 번역 장애 · DB 연결 안 됨 · Redis 오류"""
import asyncio
import time

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError
from starlette.websockets import WebSocketDisconnect


def create(client):
    r = client.post('/api/sessions', json={'consent': True, 'guideName': 'Guide Kim'})
    assert r.status_code == 201, r.text
    return r.json()


class BrokenTranslator:
    """번역 장애: 늦게 실패하거나 끝없이 기다림"""

    def __init__(self, delay: float, fail: bool = True):
        self.delay, self.fail, self.calls = delay, fail, 0

    async def translate(self, text, lang, notice=False):
        self.calls += 1
        await asyncio.sleep(self.delay)
        if self.fail:
            raise TimeoutError('translate down')
        return 'translated'


def receive_until(ws, kind, limit=10):
    for _ in range(limit):
        m = ws.receive_json()
        if m['type'] == kind:
            return m
    raise AssertionError(f'{kind} 이 안 옴')


def test_translation_down_sends_korean_and_keeps_guide(client, monkeypatch):
    monkeypatch.setenv('TRANSLATE_TIMEOUT', '0.3')
    monkeypatch.setenv('TRANSLATE_RETRY_AFTER', '60')
    pipeline = client.app.state.pipeline
    broken = BrokenTranslator(delay=30)  # 응답이 안 오는 번역기 (NAT 장애와 같음)
    monkeypatch.setattr(pipeline, 'translator', broken)
    monkeypatch.setattr(pipeline, 'down_until', {})
    s = create(client)
    with client.websocket_connect(f"/ws/sessions/{s['code']}/guide?token={s['guideToken']}") as g:
        g.receive_json()  # presence
        with client.websocket_connect(f"/ws/sessions/{s['code']}/listen?lang=en") as en:
            assert en.receive_json() == {'type': 'mic', 'on': False}
            receive_until(g, 'presence')

            t = time.monotonic()
            g.send_json({'type': 'text', 'textKo': '이곳은 근정전입니다.'})
            g.send_json({'type': 'ping'})  # 번역을 기다리는 동안에도 해설사 소켓은 응답
            assert receive_until(g, 'pong')
            sub = en.receive_json()
            assert sub['type'] == 'subtitle' and sub['seq'] == 1
            assert sub['lang'] == 'ko' and sub['text'].startswith('이곳은 [근정전]') and sub['cardIds'] == ['b-160']
            assert time.monotonic() - t < 5

            # 실패한 언어는 잠시 번역을 부르지 않고 바로 한국어
            g.send_json({'type': 'text', 'textKo': '경회루로 가겠습니다.'})
            sub2 = en.receive_json()
            assert sub2['seq'] == 2 and sub2['lang'] == 'ko'
            assert broken.calls == 1


def test_translation_recovers_after_wait(client, monkeypatch):
    monkeypatch.setenv('TRANSLATE_TIMEOUT', '0.3')
    monkeypatch.setenv('TRANSLATE_RETRY_AFTER', '0')
    pipeline = client.app.state.pipeline
    monkeypatch.setattr(pipeline, 'down_until', {})
    monkeypatch.setattr(pipeline, 'translator', BrokenTranslator(delay=0))
    s = create(client)
    with client.websocket_connect(f"/ws/sessions/{s['code']}/guide?token={s['guideToken']}") as g:
        g.receive_json()
        with client.websocket_connect(f"/ws/sessions/{s['code']}/listen?lang=th") as th:
            th.receive_json()
            g.send_json({'type': 'text', 'textKo': '첫 문장'})
            assert th.receive_json()['lang'] == 'ko'
            monkeypatch.setattr(pipeline, 'translator', BrokenTranslator(delay=0, fail=False))
            g.send_json({'type': 'text', 'textKo': '둘째 문장'})
            sub = th.receive_json()
            assert sub['lang'] == 'th' and sub['text'] == 'translated'


def test_subtitles_keep_order_when_translation_is_slow(client, monkeypatch):
    monkeypatch.setenv('TRANSLATE_TIMEOUT', '5')
    pipeline = client.app.state.pipeline
    monkeypatch.setattr(pipeline, 'down_until', {})
    monkeypatch.setattr(pipeline, 'translator', BrokenTranslator(delay=0.2, fail=False))
    s = create(client)
    with client.websocket_connect(f"/ws/sessions/{s['code']}/guide?token={s['guideToken']}") as g:
        g.receive_json()
        with client.websocket_connect(f"/ws/sessions/{s['code']}/listen?lang=en") as en:
            en.receive_json()
            for n in range(3):
                g.send_json({'type': 'text', 'textKo': f'문장 {n}'})
            assert [en.receive_json()['seq'] for _ in range(3)] == [1, 2, 3]


@pytest.fixture
def no_db(monkeypatch):
    """DB 에 연결할 수 없는 앱 (닫힌 포트)"""
    import fakeredis
    from app import store
    from app.factory import create_app
    monkeypatch.setenv('DATABASE_URL', 'postgresql://postgres:x@127.0.0.1:9/none?connect_timeout=1')
    monkeypatch.setenv('DB_POOL_TIMEOUT', '1')
    monkeypatch.setattr(store, 'make_redis', lambda: fakeredis.FakeAsyncRedis(decode_responses=True))
    with TestClient(create_app(rest=True)) as c:
        yield c


@pytest.mark.parametrize('path', ['/api/notices', '/api/tours/today', '/api/card?id=b-160', '/api/health?deep=1'])
def test_db_down_is_quick_503(no_db, path):
    t = time.monotonic()
    r = no_db.get(path)
    assert r.status_code == 503 and r.json() == {'error': '서버를 준비 중입니다'}
    assert time.monotonic() - t < 3


def test_health_without_deep_does_not_touch_db(no_db):
    r = no_db.get('/api/health')
    assert r.status_code == 200 and 'db' not in r.json()


def test_deep_health_ok(client):
    r = client.get('/api/health', params={'deep': 1})
    assert r.status_code == 200 and r.json()['db'] == 'ok'


def raise_redis(*a, **k):
    raise RedisConnectionError('Error 111 connecting to redis:6379. Connection refused.')


def test_redis_down_closes_guide_with_1013(client, monkeypatch):
    s = create(client)
    import app.live.routes as routes
    monkeypatch.setattr(routes, 'mark_live', raise_redis)
    with pytest.raises(WebSocketDisconnect) as e:
        with client.websocket_connect(f"/ws/sessions/{s['code']}/guide?token={s['guideToken']}") as g:
            g.receive_json()
    assert e.value.code == 1013


def test_redis_down_closes_listener_with_1013(client, monkeypatch):
    s = create(client)
    from app import store
    monkeypatch.setattr(store, 'add_listener', raise_redis)
    with pytest.raises(WebSocketDisconnect) as e:
        with client.websocket_connect(f"/ws/sessions/{s['code']}/listen?lang=en") as w:
            w.receive_json()
    assert e.value.code == 1013


def test_guide_disconnect_flushes_last_stt_sentence(client, monkeypatch):
    """해설사가 끊길 때 STT 가 close() 에서 내보낸 마지막 문장도 자막으로 나감 (PR #34 리뷰 1)"""
    import app.live.routes as routes

    class FlushSTT:
        utterance = False

        def __init__(self, on_final, hints):
            self.on_final = on_final

        async def feed(self, chunk, location):
            pass

        async def close(self):
            await self.on_final('마지막 문장입니다.')

    monkeypatch.setattr(routes, 'make_stt', FlushSTT)
    s = create(client)
    with client.websocket_connect(f"/ws/sessions/{s['code']}/listen?lang=ko") as w:
        w.receive_json()
        with client.websocket_connect(f"/ws/sessions/{s['code']}/guide?token={s['guideToken']}") as g:
            g.receive_json()
        got = [w.receive_json(), w.receive_json()]  # 마이크 꺼짐은 끊긴 직후, 남은 문장은 그 뒤
    assert got[0] == {'type': 'mic', 'on': False}
    assert (got[1]['type'], got[1]['text']) == ('subtitle', '마지막 문장입니다.')


def test_guide_disconnect_finishes_sentence_in_progress(client, monkeypatch):
    """끊기는 순간 번역 중이던 문장도 버리지 않음"""
    monkeypatch.setenv('TRANSLATE_TIMEOUT', '5')
    pipeline = client.app.state.pipeline
    monkeypatch.setattr(pipeline, 'down_until', {})
    monkeypatch.setattr(pipeline, 'translator', BrokenTranslator(delay=0.5, fail=False))
    s = create(client)
    with client.websocket_connect(f"/ws/sessions/{s['code']}/listen?lang=en") as w:
        w.receive_json()
        with client.websocket_connect(f"/ws/sessions/{s['code']}/guide?token={s['guideToken']}") as g:
            g.receive_json()
            g.send_json({'type': 'text', 'textKo': '첫 문장'})
            g.send_json({'type': 'text', 'textKo': '둘째 문장'})
            g.send_json({'type': 'ping'})
            receive_until(g, 'pong')  # 두 문장이 대기열에 들어간 뒤 끊음
        got = [w.receive_json() for _ in range(3)]
    assert {'type': 'mic', 'on': False} in got
    assert [m['seq'] for m in got if m['type'] == 'subtitle'] == [1, 2]


def test_redis_error_during_listen_closes_1013(client, monkeypatch):
    """세션 도중(구독 중) Redis 오류 → 관람객 소켓 1013 (PR #34 리뷰 2)"""
    import app.live.routes as routes

    async def broken_forward(*a, **k):
        await asyncio.sleep(0.1)
        raise_redis()

    monkeypatch.setattr(routes, 'forward', broken_forward)
    s = create(client)
    with pytest.raises(WebSocketDisconnect) as e:
        with client.websocket_connect(f"/ws/sessions/{s['code']}/listen?lang=en") as w:
            for _ in range(5):
                w.receive_json()
    assert e.value.code == 1013


def test_redis_error_during_guide_closes_1013(client, monkeypatch):
    """세션 도중 해설사 메시지 처리에서 Redis 오류 → 해설사 소켓 1013"""
    from app import store
    s = create(client)
    with pytest.raises(WebSocketDisconnect) as e:
        with client.websocket_connect(f"/ws/sessions/{s['code']}/guide?token={s['guideToken']}") as g:
            g.receive_json()
            monkeypatch.setattr(store, 'set_location', raise_redis)
            g.send_json({'type': 'location', 'poiId': 'place:p-1'})
            for _ in range(5):
                g.receive_json()
    assert e.value.code == 1013


def test_guide_reconnect_keeps_new_mic_on(client, monkeypatch):
    """끊긴 연결의 남은 문장 처리가 늦게 끝나도, 다시 연결한 해설사가 켠 마이크를 끄지 않음 (PR #34 리뷰 3)"""
    import time
    monkeypatch.setenv('TRANSLATE_TIMEOUT', '5')
    pipeline = client.app.state.pipeline
    monkeypatch.setattr(pipeline, 'down_until', {})
    monkeypatch.setattr(pipeline, 'translator', BrokenTranslator(delay=1.5, fail=False))
    s = create(client)
    url = f"/ws/sessions/{s['code']}/guide?token={s['guideToken']}"
    with client.websocket_connect(f"/ws/sessions/{s['code']}/listen?lang=en") as w:
        w.receive_json()
        with client.websocket_connect(url) as g:
            g.receive_json()
            g.send_json({'type': 'mic', 'on': True})
            g.send_json({'type': 'text', 'textKo': '첫 문장'})
            g.send_json({'type': 'text', 'textKo': '둘째 문장'})
            g.send_json({'type': 'ping'})
            receive_until(g, 'pong')
        time.sleep(1.0)  # FE backoff(1)
        with client.websocket_connect(url) as g2:
            g2.receive_json()
            g2.send_json({'type': 'mic', 'on': True})
            g2.send_json({'type': 'ping'})
            receive_until(g2, 'pong')
            seqs = []
            while len(seqs) < 2:  # 이전 연결의 남은 두 문장이 다 나갈 때까지
                m = w.receive_json()
                if m['type'] == 'subtitle':
                    seqs.append(m['seq'])
            assert seqs == [1, 2]
            assert client.get(f"/api/sessions/{s['code']}").json()['micOn'] is True


def test_guide_stt_setup_error_leaves_no_subscription(client, monkeypatch):
    """음성 인식 준비(make_stt)가 실패해도 공용 구독(hub)에 해설사 대기열이 남지 않음 (PR #59 리뷰 2)"""
    import app.live.routes as routes

    def broken_stt(*a, **k):
        raise KeyError('STT_PROVIDER')
    monkeypatch.setattr(routes, 'make_stt', broken_stt)
    s = create(client)
    with pytest.raises(Exception):
        with client.websocket_connect(f"/ws/sessions/{s['code']}/guide?token={s['guideToken']}") as g:
            g.receive_json()
    assert client.app.state.hub.queues == {}
