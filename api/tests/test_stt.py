"""STT 벤치마크 v2 반영: 위치별 사전 · 후처리 사전 · 집 서버 Whisper 호출"""
import asyncio
import json

import httpx
import pytest

from app.live import postcorrect
from app.live.hints import Hints
from app.live.stt import WhisperHttpSTT, needs_postcorrect


def test_jamo_similarity_matches_report():
    # 보고서 3.5: 한 음절만 틀린 3음절 단어는 자모 단위로 0.92~0.93
    assert 0.9 < postcorrect.similarity('흑례문', '흥례문') < 0.95
    assert postcorrect.similarity('근정전', '근정전') == 1.0


@pytest.mark.parametrize('heard, fixed', [
    ('흑례문을 지나면', '흥례문을 지나면'),      # 보고서의 바로잡은 예 (조사는 그대로)
    ('신문문 쪽으로', '신무문 쪽으로'),
    ('경회로에서는', '경회루에서는'),
    ('건축문은 동쪽 문입니다', '건춘문은 동쪽 문입니다'),
    ('근정전 앞 월대', '근정전 앞 월대'),        # 이미 맞으면 그대로
])
def test_postcorrect_examples(heard, fixed):
    terms = ['흥례문', '신무문', '경회루', '건춘문', '근정전', '월대']
    assert postcorrect.correct(heard, terms) == fixed


def test_postcorrect_skips_one_syllable_and_unrelated():
    assert postcorrect.correct('칸 사이로 보세요', ['칸']) == '칸 사이로 보세요'
    assert postcorrect.correct('오늘 날씨가 좋습니다', ['근정전', '경회루']) == '오늘 날씨가 좋습니다'


def test_postcorrect_multi_word_term():
    assert postcorrect.correct('일월오봉도 병풍', ['일월오봉도 병풍']) == '일월오봉도 병풍'
    assert postcorrect.correct('일원오봉도 병풍이 있습니다', ['일월오봉도 병풍']) == '일월오봉도 병풍이 있습니다'


def test_needs_postcorrect(monkeypatch):
    monkeypatch.delenv('STT_POSTCORRECT', raising=False)
    monkeypatch.setenv('STT_PROVIDER', 'whisper_http')
    assert not needs_postcorrect()  # 받아쓰기 사전을 넣는 엔진에는 안 씀
    monkeypatch.setenv('STT_PROVIDER', 'transcribe')
    assert needs_postcorrect()
    monkeypatch.setenv('STT_POSTCORRECT', '0')
    assert not needs_postcorrect()


def test_hints_prompt(tmp_path, monkeypatch):
    path = tmp_path / 'hints.json'
    path.write_text(json.dumps({'_note': 'x', 'place:geunjeongjeon': ['근정전', '월대']}, ensure_ascii=False))
    monkeypatch.setenv('STT_HINTS_PATH', str(path))
    h = Hints.load()
    assert h.prompt('place:geunjeongjeon') == '경복궁 해설입니다. 근정전, 월대.'
    assert h.prompt(None) == '경복궁 해설입니다.' and h.terms('nowhere') == []
    monkeypatch.setenv('STT_HINTS_PATH', str(tmp_path / 'missing.json'))
    assert Hints.load().by_location == {}


def run(coro):
    return asyncio.run(coro)


def make_stt(monkeypatch, handler, urls='http://z6g4:9000,http://macmini:9000'):
    monkeypatch.setenv('STT_HTTP_URLS', urls)
    monkeypatch.setenv('STT_HTTP_TOKEN', 'secret')
    finals = []

    async def on_final(text):
        finals.append(text)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return WhisperHttpSTT(on_final, Hints({'place:geunjeongjeon': ['근정전', '월대']}), client=client), finals


def test_whisper_sends_audio_prompt_and_token(monkeypatch):
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200, json={'text': ' 이곳은 근정전입니다. ', 'seconds': 0.28})
    stt, finals = make_stt(monkeypatch, handler)
    run(stt.feed(b'RIFF....audio', 'place:geunjeongjeon'))
    assert finals == ['이곳은 근정전입니다.']
    req = seen[0]
    assert str(req.url) == 'http://z6g4:9000/transcribe' and req.headers['authorization'] == 'Bearer secret'
    body = req.content.decode('utf-8', 'replace')
    assert '경복궁 해설입니다. 근정전, 월대.' in body and 'RIFF....audio' in body


def test_whisper_falls_back_to_next_server(monkeypatch):
    def handler(req):
        if req.url.host == 'z6g4':
            raise httpx.ConnectError('down')
        return httpx.Response(200, json={'text': '경회루입니다'})
    stt, finals = make_stt(monkeypatch, handler)
    run(stt.feed(b'a', None))
    assert finals == ['경회루입니다']


def test_whisper_all_down_raises(monkeypatch):
    stt, finals = make_stt(monkeypatch, lambda req: httpx.Response(503))
    with pytest.raises(RuntimeError):
        run(stt.feed(b'a', None))
    assert finals == []


def test_whisper_ignores_empty_text_and_huge_audio(monkeypatch):
    stt, finals = make_stt(monkeypatch, lambda req: httpx.Response(200, json={'text': '  '}))
    run(stt.feed(b'a', None))
    assert finals == []
    with pytest.raises(ValueError):
        run(stt.feed(b'x' * 2_000_001, None))


class FakeInput:
    def __init__(self):
        self.chunks, self.ended = [], False

    async def send_audio_event(self, audio_chunk):
        self.chunks.append(audio_chunk)

    async def end_stream(self):
        self.ended = True


class FakeStream:
    def __init__(self):
        self.input_stream = FakeInput()
        self.output_stream = self._events()

    async def _events(self):
        return
        yield


class BadRequestException(Exception):
    """amazon_transcribe.exceptions.BadRequestException 대신 (이름으로 판단하는 길도 확인)"""


def transcribe_stt(monkeypatch, fail: set, real_error=True):
    from app.live.stt import TranscribeSTT
    monkeypatch.setenv('TRANSCRIBE_VOCABULARY_PREFIX', 'gg-')
    monkeypatch.delenv('TRANSCRIBE_VOCABULARY', raising=False)
    try:
        from amazon_transcribe.exceptions import BadRequestException as Real
    except ImportError:
        Real = BadRequestException
    stt = TranscribeSTT(lambda text: None, Hints({'place:a': ['근정전'], 'place:b': ['경회루']}))
    opened = []

    async def start(vocab):
        opened.append(vocab)
        if vocab in fail:
            raise (Real('The requested vocabulary couldn\'t be found.') if real_error else RuntimeError('network'))
        return FakeStream()
    stt._start = start
    return stt, opened


def test_transcribe_falls_back_without_missing_vocabulary(monkeypatch):
    stt, opened = transcribe_stt(monkeypatch, fail={'gg-place-a'})

    async def go():
        await stt.feed(b'1', 'place:a')   # 어휘 없음 → 어휘 없이 다시 엶
        await stt.feed(b'2', 'place:a')   # 같은 어휘로 다시 시도하지 않음
        await stt.feed(b'3', 'place:b')   # 다른 위치 어휘는 그대로 씀
        chunks = stt.stream.input_stream.chunks
        await stt.close()
        return chunks
    assert run(go()) == [b'3']
    assert opened == ['gg-place-a', None, 'gg-place-b']
    assert stt.bad_vocabs == {'gg-place-a'}


def test_transcribe_other_errors_still_raise(monkeypatch):
    stt, opened = transcribe_stt(monkeypatch, fail={'gg-place-a'}, real_error=False)
    with pytest.raises(RuntimeError):
        run(stt.feed(b'1', 'place:a'))
    assert opened == ['gg-place-a'] and stt.bad_vocabs == set()


@pytest.mark.parametrize('heard, fixed', [
    ('경위로는 왕이 연회를 열던 누각입니다', '경회루는 왕이 연회를 열던 누각입니다'),  # AWS 시험 결과 (조사 그대로)
    ('경위로에서 보면', '경회루에서 보면'),
    ('경위로', '경회루'),
    ('저기 경위로.', '저기 경회루.'),
    ('근정전 앞', '근정전 앞'),
])
def test_corrections_table(heard, fixed):
    assert postcorrect.apply_corrections(heard, (('경위로', '경회루'),)) == fixed


def test_default_corrections_file():
    """기본 표 (api/data/stt_corrections.json): 현장 녹음에서 유사도 보정이 못 잡은 오인식"""
    table = postcorrect._load_corrections(str(postcorrect.DEFAULT_CORRECTIONS))
    text = '경위로를 지나 통회문과 흑미문, 통계석이 보입니다'
    assert postcorrect.apply_corrections(text, table) == '경회루를 지나 홍예문과 흥례문, 품계석이 보입니다'


def test_corrections_file_and_longest_first(tmp_path, monkeypatch):
    path = tmp_path / 'c.json'
    path.write_text(json.dumps({'_note': 'x', '경위': '틀림', '경위로': '경회루', '띄어 쓴 키': '무시'}, ensure_ascii=False))
    monkeypatch.setenv('STT_CORRECTIONS_PATH', str(path))
    assert postcorrect.apply_corrections('경위로는') == '경회루는'
    monkeypatch.setenv('STT_CORRECTIONS_PATH', str(tmp_path / 'missing.json'))
    assert postcorrect.apply_corrections('경위로는') == '경위로는'  # 파일이 없으면 그대로


def test_default_corrections_file_has_gyeonghoeru(monkeypatch):
    monkeypatch.delenv('STT_CORRECTIONS_PATH', raising=False)
    assert ('경위로', '경회루') in postcorrect.corrections()


def test_pipeline_correct_order_and_switch(monkeypatch):
    from app.live.pipeline import correct
    monkeypatch.delenv('STT_CORRECTIONS_PATH', raising=False)
    monkeypatch.setenv('STT_POSTCORRECT', '1')
    # 표로 먼저 경위로→경회루, 그다음 유사도 보정으로 흑례문→흥례문
    assert correct('경위로는 흑례문 뒤', ['흥례문']) == '경회루는 흥례문 뒤'
    monkeypatch.setenv('STT_POSTCORRECT', '0')
    assert correct('경위로는 흑례문 뒤', ['흥례문']) == '경위로는 흑례문 뒤'


def test_shipped_hints_file_is_keyed_by_poi_id(monkeypatch):
    from pathlib import Path
    import app
    path = Path(app.__file__).resolve().parents[1] / 'data' / 'stt_hints.json'
    monkeypatch.setenv('STT_HINTS_PATH', str(path))
    h = Hints.load()
    assert all(k.startswith('place:') for k in h.by_location)
    assert '경회루' in h.terms('place:gyeonghoeru-pavilion') and '근정전' in h.terms('place:geunjeongjeon-hall')


def test_transcribe_input_stream_rests_when_empty():
    # #42: 보낼 오디오가 없을 때 awscrt 가 쉬지 않고 다시 읽어 CPU 100% → 빈 읽기마다 잠깐 쉬게 함
    import time

    from amazon_transcribe.structures import BufferableByteStream

    from app.live.stt import calm_crt_polling, TranscribeSTT
    TranscribeSTT(lambda text: None, Hints({}))   # 처음 만들 때 적용됨
    patched = BufferableByteStream.read
    calm_crt_polling()
    assert BufferableByteStream.read is patched     # 두 번 감싸지 않음

    s = BufferableByteStream()
    t = time.perf_counter()
    with pytest.raises(BlockingIOError):            # 비었을 때: 쉬었다가 같은 신호를 냄 (awscrt 계약 그대로)
        s.read(10)
    assert time.perf_counter() - t >= 0.004
    s.write(b'abcdef')
    assert s.read(4) == b'abcd' and s.read() == b'ef'   # 오디오가 있으면 그대로
    buf = bytearray(4)
    s.write(b'xy')
    assert s.readinto(buf) == 2 and bytes(buf[:2]) == b'xy'
    s.end_stream()
    assert s.read() == b''                          # 끝나면 빈 값 (쉬지 않음)
