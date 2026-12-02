"""받아쓰기 Luna 보정 (gunggeum-ai-stt main 52d5e10 tests/test_luna_correct.py, 이슈 #37)
import 경로만 바꿈. 이 리포에는 pytest-asyncio 가 없어 맨 아래에서 async 검사를 asyncio.run 으로 감쌈"""
import asyncio
import functools
import json
import sys
import types

from app.live import luna_correct as lc

TERMS = ["임진왜란", "근정전"]
HEARD = "임진왜한테 소실됐다가 다시 지었습니다"


class FakeResponses:
    """Responses API 자리에 끼우는 가짜. 받은 요청을 남기고 정해 둔 답(또는 예외)을 냄"""

    def __init__(self, output_text=None, error=None, delay=0.0):
        self.output_text, self.error, self.delay = output_text, error, delay
        self.calls = []

    async def create(self, **kw):
        self.calls.append(kw)
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return types.SimpleNamespace(output_text=self.output_text)


def client(**kw):
    return types.SimpleNamespace(responses=FakeResponses(**kw))


async def test_returns_corrected_sentence():
    c = client(output_text=json.dumps({"corrected": "임진왜란에 소실됐다가 다시 지었습니다"}, ensure_ascii=False))
    assert await lc.luna_correct(HEARD, TERMS, client=c) == "임진왜란에 소실됐다가 다시 지었습니다"


async def test_request_matches_measured_settings():
    """11/22 측정(slm_correct_eval.py --openai gpt-6-luna --force-format)과 같은 요청"""
    c = client(output_text=json.dumps({"corrected": HEARD}, ensure_ascii=False))
    await lc.luna_correct(HEARD, TERMS, client=c)
    (kw,) = c.responses.calls
    assert kw["model"] == "gpt-6-luna"
    assert kw["reasoning"] == {"effort": "none"}
    assert kw["max_output_tokens"] == 256
    assert kw["instructions"] == lc.SYSTEM
    assert kw["input"] == f"용어 목록: 임진왜란, 근정전\n문장: {HEARD}"
    fmt = kw["text"]["format"]
    assert fmt["type"] == "json_schema" and fmt["strict"] is True
    assert fmt["schema"]["required"] == ["corrected"]


async def test_request_uses_fast_tier():
    """번역과 동시에 돌려도 3초 안에 들도록 빠른 처리로 부름 (12/1 측정: 교정 열에 아홉 1.81초, 이슈 #44)"""
    c = client(output_text=json.dumps({"corrected": HEARD}, ensure_ascii=False))
    await lc.luna_correct(HEARD, TERMS, client=c)
    (kw,) = c.responses.calls
    assert kw["service_tier"] == "fast"


async def test_doubled_json_reads_first():
    """같은 JSON 이 두 번 이어 붙어 올 때 (gunggeum-be ask.py llm_json 과 같은 처리)"""
    one = json.dumps({"corrected": "임진왜란에 소실됐다가 다시 지었습니다"}, ensure_ascii=False)
    assert await lc.luna_correct(HEARD, TERMS, client=client(output_text=one + one)) == "임진왜란에 소실됐다가 다시 지었습니다"


async def test_error_keeps_input():
    c = client(error=RuntimeError("429"))
    assert await lc.luna_correct(HEARD, TERMS, client=c) == HEARD


async def test_slow_answer_keeps_input():
    c = client(output_text=json.dumps({"corrected": "늦은 답"}, ensure_ascii=False), delay=0.5)
    assert await lc.luna_correct(HEARD, TERMS, client=c, timeout=0.05) == HEARD


async def test_broken_or_empty_answer_keeps_input():
    for out in ["고친 문장입니다", json.dumps({"corrected": "  "})]:
        assert await lc.luna_correct(HEARD, TERMS, client=client(output_text=out)) == HEARD


async def test_no_terms_skips_call():
    c = client(output_text=json.dumps({"corrected": "바뀜"}, ensure_ascii=False))
    assert await lc.luna_correct(HEARD, [], client=c) == HEARD
    assert c.responses.calls == []


async def test_no_key_keeps_input(monkeypatch):
    """기본 클라이언트를 만들다 실패해도(키 없음·패키지 없음) 예외 대신 받은 문장"""
    monkeypatch.setitem(sys.modules, "openai", types.SimpleNamespace(AsyncOpenAI=lambda **kw: None))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(lc, "_client", None)
    assert await lc.luna_correct(HEARD, TERMS) == HEARD


def test_default_client_uses_server_key_without_retries(monkeypatch):
    made = {}

    class FakeAsyncOpenAI:
        def __init__(self, **kw):
            made.update(kw)

    monkeypatch.setitem(sys.modules, "openai", types.SimpleNamespace(AsyncOpenAI=FakeAsyncOpenAI))
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    lc.make_client()
    assert made["api_key"] == "test-key" and made["max_retries"] == 0


def _sync(f):
    @functools.wraps(f)
    def run(*a, **k):
        return asyncio.run(f(*a, **k))
    return run


for _name, _f in list(globals().items()):
    if _name.startswith('test_') and asyncio.iscoroutinefunction(_f):
        globals()[_name] = _sync(_f)


# ---------- pipeline 연결 (이슈 #37) ----------

def _guide_text(client, text):
    s = client.post('/api/sessions', json={'consent': True, 'guideName': 'Guide Kim'}).json()
    with client.websocket_connect(f"/ws/sessions/{s['code']}/guide?token={s['guideToken']}") as g:
        g.receive_json()  # presence
        g.send_json({'type': 'text', 'textKo': text})
        return g.receive_json()


def _fake_luna(monkeypatch):
    calls = []

    async def fake(text, terms):
        calls.append((text, terms))
        return text.replace('임진왜한테', '임진왜란에')

    import app.live.pipeline as pipeline
    monkeypatch.setattr(pipeline, 'luna_correct', fake)
    return calls


def test_pipeline_uses_luna_after_server_correction(client, monkeypatch):
    calls = _fake_luna(monkeypatch)
    monkeypatch.setenv('STT_POSTCORRECT', '1')
    monkeypatch.setenv('STT_LUNA', '1')
    m = _guide_text(client, HEARD)
    assert m['type'] == 'transcript' and m['textKo'] == '임진왜란에 소실됐다가 다시 지었습니다'
    assert len(calls) == 1


def test_pipeline_skips_luna_when_server_correction_off(client, monkeypatch):
    calls = _fake_luna(monkeypatch)
    monkeypatch.setenv('STT_POSTCORRECT', '0')
    monkeypatch.setenv('STT_LUNA', '1')
    assert _guide_text(client, HEARD)['textKo'] == HEARD
    assert calls == []


def test_pipeline_luna_switch_off(client, monkeypatch):
    calls = _fake_luna(monkeypatch)
    monkeypatch.setenv('STT_POSTCORRECT', '1')
    monkeypatch.setenv('STT_LUNA', '0')
    assert _guide_text(client, HEARD)['textKo'] == HEARD
    assert calls == []


def test_tests_never_call_real_luna(client, monkeypatch):
    """client 픽스처는 STT_LUNA=0 → 서버 교정이 켜져도 실제 Luna 를 부르지 않음 (PR #39 리뷰)"""
    def boom():
        raise AssertionError('실제 OpenAI 클라이언트를 만들려 함')
    monkeypatch.setattr(lc, 'make_client', boom)
    monkeypatch.setattr(lc, '_client', None)
    monkeypatch.setenv('STT_POSTCORRECT', '1')
    assert _guide_text(client, HEARD)['textKo'] == HEARD
