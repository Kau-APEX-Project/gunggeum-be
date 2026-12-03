"""자막 Luna 번역 (gunggeum-ai-stt main 611a1eb tests/test_luna_translate.py, 이슈 #44)
import 경로만 바꿈. 이 리포에는 pytest-asyncio 가 없어 맨 아래에서 async 검사를 asyncio.run 으로 감쌈"""
import asyncio
import functools
import json
import sys
import types

import pytest

from app.live import luna_translate as lt

# 서버(gunggeum-be translate.py wrap_terms·wrap_years)가 감싼 꼴 그대로
WRAPPED = ('<span translate="no">1890</span>년에 <span translate="no">Sinjeongwanghu</span>가 승하하자 '
           '<span translate="no">Binjeon</span>은 <span translate="no">Taewonjeon</span>에 설치됐습니다.')
EN = ('In 1890, when <span translate="no">Sinjeongwanghu</span> passed away, the <span translate="no">Binjeon</span> '
      'was set up in <span translate="no">Taewonjeon</span>.')
TH = ('ในปี 1890 เมื่อ <span translate="no">Sinjeongwanghu</span> สวรรคต <span translate="no">Binjeon</span> '
      'ได้ถูกจัดตั้งขึ้นที่ <span translate="no">Taewonjeon</span>')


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


def answer(text):
    return json.dumps({"translation": text}, ensure_ascii=False)


async def test_returns_translation_with_marks_kept():
    """감싼 표시는 그대로 돌려줌 → 서버 unwrap_terms 가 카드 표기로 바꿈"""
    assert await lt.luna_translate(WRAPPED, "en", client=client(output_text=answer(EN))) == EN


async def test_request_settings():
    """12/1 빠른 처리 측정(STT학습데이터/Benchmark/translate_general/e2e_fast.py)과 같은 설정.
    단 연도 표시는 떼고 보냄(측정 때는 붙여 보냈음) — test_year_marks_removed_before_sending"""
    c = client(output_text=answer(TH))
    await lt.luna_translate(WRAPPED, "th", client=c)
    (kw,) = c.responses.calls
    assert kw["model"] == "gpt-6-luna"
    assert kw["reasoning"] == {"effort": "none"}
    assert kw["service_tier"] == "fast"
    assert kw["instructions"] == lt.SYSTEM.format(lang="태국어")
    fmt = kw["text"]["format"]
    assert fmt["type"] == "json_schema" and fmt["strict"] is True
    assert fmt["schema"]["required"] == ["translation"]


async def test_year_marks_removed_before_sending():
    """연도 보호 표시는 Translate 용. Luna 에 넘기면 '년'을 한국어로 남겨 태국어 자막에 섞였음(12/1, 2문장)"""
    c = client(output_text=answer(EN))
    await lt.luna_translate(WRAPPED, "en", client=c)
    (kw,) = c.responses.calls
    assert kw["input"].startswith("1890년에 ")
    assert '<span translate="no">Sinjeongwanghu</span>' in kw["input"]  # 용어 표시는 그대로


async def test_changed_year_returns_none():
    """연도 표시를 떼고 보내므로 Luna 가 연도를 바꾸면(태국 불기 2433 등) 버림 → Translate 로 번역"""
    th_buddhist = TH.replace("1890", "2433")
    assert await lt.luna_translate(WRAPPED, "th", client=client(output_text=answer(th_buddhist))) is None


async def test_doubled_json_reads_first():
    out = answer(EN)
    assert await lt.luna_translate(WRAPPED, "en", client=client(output_text=out + out)) == EN


@pytest.mark.parametrize("bad", [
    "ในปี 1890 เมื่อ 신정왕후 สวรรคต",                 # 한글이 남음
    "ในปี 1926 ยองชุมุน ถูก拆ออก",                      # 한자
    "ในปี 1993 พบ ยูгу ที่โรงแรม",                      # 키릴 문자
    "… được trang trí lộng lẫy bằng cách ghép nhiều …",  # 베트남어
])
async def test_other_script_returns_none(bad):
    """언어가 섞인 번역은 버림 → 서버가 Translate 로 번역"""
    assert await lt.luna_translate(WRAPPED, "th", client=client(output_text=answer(bad))) is None


@pytest.mark.parametrize("lang, ok", [
    ("en", "Jibokjae has been renovated as a book café."),                      # 영어에도 쓰는 악센트 글자 (해설 U191)
    ("th", "อิน (仁) อึย (義) เย (禮) จี (智) และชิน (信)"),                       # 괄호 속 한자 풀이 (해설 U038)
    ("th", "มีรูปทรงคล้ายอักษรจีน “八” ส่วน อูจินกักจิบุง"),                       # 따옴표 속 한자 (해설 U300)
])
async def test_explanatory_marks_kept(lang, ok):
    """뜻을 풀이하려고 괄호·따옴표 안에 홀로 둔 한자, 영어 낱말의 악센트는 섞인 글자로 보지 않음"""
    no_year = '<span translate="no">Jibokjae</span>는 작은 도서관으로 고쳤습니다.'  # 연도 검사와 섞이지 않게
    assert await lt.luna_translate(no_year, lang, client=client(output_text=answer(ok))) == ok


async def test_thai_in_english_returns_none():
    assert await lt.luna_translate(WRAPPED, "en", client=client(output_text=answer(TH))) is None


async def test_error_returns_none():
    assert await lt.luna_translate(WRAPPED, "en", client=client(error=RuntimeError("429"))) is None


async def test_slow_answer_returns_none():
    c = client(output_text=answer(EN), delay=0.5)
    assert await lt.luna_translate(WRAPPED, "en", client=c, timeout=0.05) is None


async def test_broken_or_empty_answer_returns_none():
    for out in ["번역입니다", json.dumps({"translation": "  "})]:
        assert await lt.luna_translate(WRAPPED, "en", client=client(output_text=out)) is None


async def test_no_key_returns_none(monkeypatch):
    """기본 클라이언트를 만들다 실패해도(키 없음·패키지 없음) 예외 대신 None"""
    monkeypatch.setitem(sys.modules, "openai", types.SimpleNamespace(AsyncOpenAI=lambda **kw: None))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(lt, "_client", None)
    assert await lt.luna_translate(WRAPPED, "en") is None


def test_timeout_keeps_worst_case_near_3s():
    """늦으면 Translate 로 다시 번역하므로 최악은 받아쓰기 0.8 + 한도 + Translate 약 0.24초.
    한도 2초면 약 3.04초 (12/1 녹음 180문장 중 교정이 안 바꾼 140문장에서 Luna 번역을 버리는 문장 19개)"""
    assert lt.TIMEOUT == 2.0


def test_default_client_uses_server_key_without_retries(monkeypatch):
    made = {}

    class FakeAsyncOpenAI:
        def __init__(self, **kw):
            made.update(kw)

    monkeypatch.setitem(sys.modules, "openai", types.SimpleNamespace(AsyncOpenAI=FakeAsyncOpenAI))
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    lt.make_client()
    assert made["api_key"] == "test-key" and made["max_retries"] == 0


def _sync(f):
    @functools.wraps(f)
    def run(*a, **k):
        return asyncio.run(f(*a, **k))
    return run


for _name, _f in list(globals().items()):
    if _name.startswith('test_') and asyncio.iscoroutinefunction(_f):
        globals()[_name] = _sync(_f)


# ---------- pipeline 연결 (이슈 #44) ----------

TEXT = '여기서 잠시 쉬었다 가겠습니다'


class FakeTranslator:
    """Translate 자리(translate)와 Luna 자리(luna)를 따로 세는 가짜 번역기"""

    def __init__(self, luna=None, luna_error=None, luna_delay=0.0):
        self.luna_out, self.luna_error, self.luna_delay = luna, luna_error, luna_delay
        self.translate_calls, self.luna_calls, self.luna_cancelled = [], [], 0

    async def translate(self, text, lang, notice=False):
        self.translate_calls.append((text, lang))
        return f'T:{text}'

    async def luna(self, text, lang):
        self.luna_calls.append((text, lang))
        try:
            if self.luna_delay:
                await asyncio.sleep(self.luna_delay)
        except asyncio.CancelledError:
            self.luna_cancelled += 1
            raise
        if self.luna_error:
            raise self.luna_error
        return None if self.luna_out is None else f'{self.luna_out}{text}'


def _subtitle(client, monkeypatch, fake, fixed=None):
    """해설 문장 하나를 넣고 영어 관람객이 받은 자막. fixed 를 주면 Luna 교정이 문장을 그렇게 바꿈"""
    import app.live.pipeline as pipeline

    async def fake_correct(text, terms):
        await asyncio.sleep(0.05)  # 실제 교정처럼 잠시 기다림 → 그사이 Luna 번역 작업이 시작됨
        return fixed or text
    monkeypatch.setattr(pipeline, 'luna_correct', fake_correct)
    monkeypatch.setenv('STT_POSTCORRECT', '1')
    monkeypatch.setenv('STT_LUNA', '1')
    monkeypatch.setattr(client.app.state.pipeline, 'translator', fake)
    s = client.post('/api/sessions', json={'consent': True, 'guideName': 'Guide Kim'}).json()
    with client.websocket_connect(f"/ws/sessions/{s['code']}/guide?token={s['guideToken']}") as g:
        g.receive_json()  # presence
        with client.websocket_connect(f"/ws/sessions/{s['code']}/listen?lang=en") as en:
            assert en.receive_json() == {'type': 'mic', 'on': False}
            g.send_json({'type': 'text', 'textKo': TEXT})
            for _ in range(10):
                m = en.receive_json()
                if m['type'] == 'subtitle':
                    return m
    raise AssertionError('자막이 안 옴')


def test_pipeline_uses_luna_when_correction_unchanged(client, monkeypatch):
    """① 교정이 문장을 안 바꿈 → Luna 번역을 씀, Translate 는 안 부름"""
    monkeypatch.setenv('TRANSLATE_LUNA', '1')
    fake = FakeTranslator(luna='L:')
    sub = _subtitle(client, monkeypatch, fake)
    assert sub['lang'] == 'en' and sub['text'] == f'L:{TEXT}'
    assert fake.luna_calls == [(TEXT, 'en')] and fake.translate_calls == []


def test_pipeline_drops_luna_when_correction_changed(client, monkeypatch):
    """② 교정이 문장을 바꿈 → 띄워 둔 Luna 작업을 취소하고 고친 문장을 Translate 로"""
    monkeypatch.setenv('TRANSLATE_LUNA', '1')
    fake = FakeTranslator(luna='L:', luna_delay=5)
    fixed = '여기서 잠시 쉬었다 가겠습니다.'
    sub = _subtitle(client, monkeypatch, fake, fixed=fixed)
    assert sub['text'] == f'T:{fixed}' and sub['textKo'] == fixed
    assert fake.translate_calls == [(fixed, 'en')] and fake.luna_cancelled == 1


def test_pipeline_falls_back_to_translate_when_luna_fails(client, monkeypatch):
    """③ Luna 가 None(2초 초과·글자 검사 실패)이거나 예외 → 그 문장만 Translate"""
    monkeypatch.setenv('TRANSLATE_LUNA', '1')
    for fake in (FakeTranslator(luna=None), FakeTranslator(luna_error=RuntimeError('unwrap'))):
        sub = _subtitle(client, monkeypatch, fake)
        assert sub['lang'] == 'en' and sub['text'] == f'T:{TEXT}'
        assert fake.luna_calls == [(TEXT, 'en')] and fake.translate_calls == [(TEXT, 'en')]


def test_pipeline_luna_translate_switch_off(client, monkeypatch):
    """④ TRANSLATE_LUNA=0 → 지금처럼 Translate 만"""
    monkeypatch.setenv('TRANSLATE_LUNA', '0')
    fake = FakeTranslator(luna='L:')
    sub = _subtitle(client, monkeypatch, fake)
    assert sub['text'] == f'T:{TEXT}'
    assert fake.luna_calls == [] and fake.translate_calls == [(TEXT, 'en')]
