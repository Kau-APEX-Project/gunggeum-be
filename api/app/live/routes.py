"""라이브 투어 WebSocket (API 명세서 v0.1 7.6).

  wss://{host}/ws/sessions/{code}/guide?token=<guideToken>   해설사 (G-03)
     ← binary 오디오 (whisper_http: 발화 하나 = 프레임 하나 / transcribe: PCM 조각) · {"type":"location","poiId":"..."}
       · {"type":"mic","on":bool} · {"type":"ping"} · (개발용) {"type":"text","textKo":"..."}
     → {"type":"presence",...} · {"type":"transcript","seq","textKo"} · {"type":"mic"} · {"type":"session_ended"}
       · {"type":"pong"} · {"type":"error","message"}
  wss://{host}/ws/sessions/{code}/listen?lang=en            관람객 (T-31)
     ← {"type":"ping"} · {"type":"resume","lastSeq":37}
     → {"type":"subtitle",...} · {"type":"gap","fromSeq","toSeq"} · {"type":"mic","on"} · {"type":"session_ended"} · {"type":"pong"}

닫는 코드: 4400 잘못된 언어 · 4401 토큰 오류 · 4404 없는 세션 · 4410 이미 끝난 세션 · 1000 세션 종료
          · 1013 잠시 후 다시 연결 (Redis 재시작 등 일시 장애)."""
import asyncio
import json
import logging
import uuid
from contextlib import suppress

import re

from fastapi import APIRouter, WebSocket
from redis.exceptions import RedisError

from app import store
from app.db import ensure_schema
from app.live.hub import Hub
from app.live.stt import make_stt
from app.routes.sessions import fetch, mark_live, token_ok
from app.settings import LANGS, env, flag

log = logging.getLogger('gunggeum.live')
router = APIRouter()
POI_ID = re.compile(r'[\w:.\-]{1,80}')  # pois.json 의 id
TRY_AGAIN = 1013  # 일시 장애: 앱은 잠시 뒤 다시 연결


class Socket:
    """보내기를 한 줄로 세움 (자막 전달 태스크와 pong 응답이 동시에 보낼 수 있어서)"""

    def __init__(self, ws: WebSocket):
        self.ws, self.lock = ws, asyncio.Lock()

    async def send(self, msg: dict | str) -> None:
        async with self.lock:
            await self.ws.send_text(msg if isinstance(msg, str) else json.dumps(msg, ensure_ascii=False))


async def forward(sock: Socket, inbox_q: asyncio.Queue, stop_on_end: bool) -> None:
    """공용 Redis 구독(hub)에서 받은 메시지 → WebSocket. stop_on_end 면 session_ended 를 전한 뒤 끝냄.
    구독 연결이 끊기거나 이 소켓이 못 따라오면 RedisError 계열 예외 → 1013"""
    while True:
        data = await Hub.get(inbox_q)
        await sock.send(data)
        if stop_on_end and json.loads(data).get('type') == 'session_ended':
            return


async def inbox(ws: WebSocket):
    """받은 프레임을 하나씩 (bytes 또는 dict). 연결이 끊기면 끝"""
    while True:
        msg = await ws.receive()
        if msg['type'] == 'websocket.disconnect':
            return
        if msg.get('bytes') is not None:
            yield msg['bytes']
        elif msg.get('text') is not None:
            with suppress(json.JSONDecodeError):
                data = json.loads(msg['text'])
                if isinstance(data, dict):
                    yield data


async def run_until_first(*coros) -> None:
    """하나가 끝나면 나머지를 취소. 작업 중 Redis 오류로 끝난 것이 있으면 다시 올림 → listen·guide 가 1013 으로 닫음"""
    tasks = [asyncio.ensure_future(c) for c in coros]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for t in tasks:
            t.cancel()
        for t in tasks:
            with suppress(BaseException):
                await t
    for t in tasks:
        if not t.cancelled() and isinstance(t.exception(), RedisError):
            raise t.exception()


async def finish(coro) -> None:
    """정리 작업은 핸들러가 취소돼도 끝까지 돌게 함 (관람객 수·마이크 상태가 Redis 에 남지 않게).
    Redis 가 내려가 있으면 정리를 못 하고 넘어감 (상태는 TTL·다음 연결에서 다시 맞춰짐)"""
    try:
        await asyncio.shield(asyncio.ensure_future(coro))
    except RedisError as e:
        log.warning('소켓 정리 중 Redis 오류: %r', e)


async def redis_down(ws: WebSocket, e: Exception) -> None:
    log.warning('Redis 오류로 소켓을 닫음 (1013): %r', e)
    with suppress(Exception):
        await ws.close(code=TRY_AGAIN)


async def open_session(ws: WebSocket, code: str):
    """accept 후 세션 행을 찾음. 없으면 4404 로 닫고 None"""
    await ws.accept()
    pool = await ensure_schema(ws.app.state.pool)
    row = await fetch(pool, code)
    if row is None:
        await ws.close(code=4404)
    return pool, row


@router.websocket('/ws/sessions/{code}/listen')
async def listen(ws: WebSocket, code: str, lang: str = 'en'):
    try:
        await _listen(ws, code, lang)
    except RedisError as e:
        await redis_down(ws, e)


async def _listen(ws: WebSocket, code: str, lang: str):
    pool, row = await open_session(ws, code)
    if row is None:
        return
    if lang not in LANGS:
        return await ws.close(code=4400)
    sock, r = Socket(ws), ws.app.state.redis
    if row['status'] == 'ended':
        await sock.send({'type': 'session_ended'})
        return await ws.close(code=1000)

    conn, hub = uuid.uuid4().hex, ws.app.state.hub
    channels = (store.sub_channel(code, lang), store.ctl_channel(code))
    q = await hub.subscribe(*channels)
    try:
        await store.add_listener(r, code, conn, lang)
    except BaseException:
        await finish(hub.unsubscribe(q, *channels))
        raise
    ended = False
    try:
        await sock.send({'type': 'mic', 'on': await store.mic_on(r, code)})

        async def from_listener():
            async for msg in inbox(ws):
                if not isinstance(msg, dict):
                    continue
                if msg.get('type') == 'ping':
                    await sock.send({'type': 'pong'})
                elif msg.get('type') == 'resume':  # 재연결: 놓친 순번을 알려 줌 (자막 재전송은 안 함)
                    last, current = int(msg.get('lastSeq') or 0), await store.current_seq(r, code)
                    if current > last:
                        await sock.send({'type': 'gap', 'fromSeq': last + 1, 'toSeq': current})

        async def to_listener():
            nonlocal ended
            await forward(sock, q, stop_on_end=True)
            ended = True

        await run_until_first(from_listener(), to_listener())
    finally:
        async def cleanup():
            try:
                await store.remove_listener(r, code, conn)
            finally:
                await hub.unsubscribe(q, *channels)
            if ended:
                with suppress(Exception):
                    await ws.close(code=1000)
        await finish(cleanup())


@router.websocket('/ws/sessions/{code}/guide')
async def guide(ws: WebSocket, code: str, token: str = ''):
    try:
        await _guide(ws, code, token)
    except RedisError as e:
        await redis_down(ws, e)


async def _guide(ws: WebSocket, code: str, token: str):
    pool, row = await open_session(ws, code)
    if row is None:
        return
    if not token_ok(row, token):
        return await ws.close(code=4401)
    if row['status'] == 'ended':
        return await ws.close(code=4410)

    sock, r, pipeline = Socket(ws), ws.app.state.redis, ws.app.state.pipeline
    await mark_live(pool, r, code)
    # 확정 문장은 순서대로 따로 처리 → 번역이 늦어도 해설사 소켓의 받기·ping 이 막히지 않음
    lines: asyncio.Queue[str] = asyncio.Queue(maxsize=100)

    async def submit(text: str) -> None:
        try:
            lines.put_nowait(text)
        except asyncio.QueueFull:
            log.warning('자막 대기 문장이 100개를 넘어 버림 %s', code)

    async def worker():
        while (text := await lines.get()) is not None:  # None: 해설사 연결이 끝남 → 남은 문장까지 처리하고 멈춤
            try:
                await pipeline.handle(code, text)
            except Exception:
                log.exception('자막 처리 실패 %s', code)

    stt = make_stt(submit, pipeline.hints)
    # 구독은 make_stt 뒤에: 그 사이에 예외(STT_PROVIDER 설정 오류 등)가 나면 구독이 해제되지 않고 남음 (PR #59 리뷰 2).
    # 여기부터 아래 try 까지는 예외가 날 곳이 없고, 해제는 try 의 cleanup 에서 함
    hub, channels = ws.app.state.hub, (store.guide_channel(code), store.ctl_channel(code))  # ctl: 다른 기기에서 종료해도 알 수 있게
    q = await hub.subscribe(*channels)
    ended = False
    # 대기열 처리는 소켓 작업과 따로 둠 → 해설사가 끊겨도 처리 중이던 문장과 STT 마지막 문장이 자막으로 나감
    lines_task = asyncio.create_task(worker())
    try:
        await sock.send(await store.presence(r, code))

        async def from_guide():
            stt_failed = False
            async for msg in inbox(ws):
                if isinstance(msg, bytes):
                    try:
                        await stt.feed(msg, await store.location(r, code))
                        stt_failed = False
                    except Exception:
                        log.exception('음성 인식 실패 %s', code)
                        if not stt_failed:  # 같은 오류를 프레임마다 보내지 않음
                            await sock.send({'type': 'error', 'message': '음성 인식 연결에 실패했습니다'})
                        stt_failed = True
                elif msg.get('type') == 'location' and POI_ID.fullmatch(str(msg.get('poiId') or '')):
                    await store.set_location(r, code, msg['poiId'])  # 위치별 STT 사전을 바꿈
                elif msg.get('type') == 'mic':
                    await store.set_mic(r, code, bool(msg.get('on')))
                elif msg.get('type') == 'ping':
                    await sock.send({'type': 'pong'})
                elif msg.get('type') == 'text' and flag('ALLOW_TEXT_INPUT'):  # 개발용: STT 없이 문장을 직접 넣음
                    await submit(str(msg.get('textKo') or ''))

        async def to_guide():
            nonlocal ended
            await forward(sock, q, stop_on_end=True)
            ended = True

        await run_until_first(from_guide(), to_guide())
    finally:
        async def flush():
            """남은 문장 처리. 해설사가 다시 연결해 켠 마이크를 이 정리가 끄지 않도록 마이크 끄기 뒤에 함"""
            try:
                await stt.close()  # Transcribe 는 남은 확정 문장을 submit 으로 넘김
            finally:
                await lines.put(None)
                try:
                    await asyncio.wait_for(lines_task, float(env('GUIDE_FLUSH_TIMEOUT', '30')))
                except asyncio.TimeoutError:
                    log.warning('해설사 종료 뒤 남은 자막 처리가 늦어 멈춤 %s', code)

        async def cleanup():
            try:
                latest = await fetch(pool, code)
                if latest and latest['status'] != 'ended':
                    await store.set_mic(r, code, False)  # 해설사가 끊기면 관람객 화면에 S-04 (마이크 꺼짐). 끊긴 직후에 바로
            finally:
                try:
                    await flush()  # Redis·DB 오류가 나도 남은 문장은 처리
                finally:
                    await hub.unsubscribe(q, *channels)
            if ended:
                with suppress(Exception):
                    await ws.close(code=1000)
        await finish(cleanup())
