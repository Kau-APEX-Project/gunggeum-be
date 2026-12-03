"""확정된 한국어 문장 하나 → 언어별 자막 (아키텍처 6.4 의 3~5단계).

  후처리 사전(위치별, 약한 엔진만) → 순번(seq) → 해설사에게 인식 문장 미리보기(transcript)
  → 참여 언어마다 번역(언어 수만큼, 사람 수 아님) → 카드 링크 → Redis 채널로 발행
번역이 TRANSLATE_TIMEOUT 초 안에 안 오거나 실패하면 그 언어에는 한국어 원문을 보냄(lang: "ko", 공지와 같은 규칙).
실패한 언어는 TRANSLATE_RETRY_AFTER 초 동안 번역을 부르지 않고 바로 한국어로 보냄 (번역 장애 중 자막이 밀리지 않게).
카드 링크·카드 id 는 팀 로직 cards.link_names 를 그대로 씀 (답변과 같은 [이름](card:id) 형식)."""
import asyncio
import logging
import re
import time

import psycopg

from app import store
from app.core import use_vendor
from app.live import postcorrect
from app.live.hints import Hints
from app.live.luna_correct import luna_correct
from app.live.stt import needs_postcorrect
from app.live.translate import make_translator
from app.settings import env, iso, now

log = logging.getLogger('gunggeum.live')
LANG_NAMES = {'en': 'English', 'th': 'ภาษาไทย', 'ko': '한국어'}  # cards.link_names 가 받는 언어 이름
CARD_LINK = re.compile(r'\(card:([bt]-\d+)\)')


def correct(text_ko: str, terms: list[str]) -> str:
    """고유명사 교정 = 자주 틀리는 표기 표(정확 일치) → 위치별 후처리 사전 (STT 벤치마크 v2: 자모 Jaro-Winkler 0.85).
    받아쓰기 사전을 넣은 엔진에는 안 씀 (STT_POSTCORRECT)"""
    if not needs_postcorrect():
        return text_ko
    return postcorrect.correct(postcorrect.apply_corrections(text_ko), terms)


def card_ids(text: str) -> list[str]:
    return list(dict.fromkeys(CARD_LINK.findall(text)))


class Linker:
    """콘텐츠 DB(docs)의 전각·용어 메타데이터를 한 번 읽어 두고 문장 속 이름에 카드 링크를 붙임"""

    def __init__(self, pool):
        self.pool, self.metas = pool, None

    async def load(self) -> list[dict]:
        if self.metas is None:
            try:
                async with self.pool.connection() as c:
                    rows = await (await c.execute(
                        "select meta from docs where meta->>'type' in ('building', 'term') order by pos")).fetchall()
                self.metas = [x['meta'] for x in rows]
            except psycopg.errors.UndefinedTable:
                log.warning('docs 테이블이 없어 카드 링크 없이 자막을 보냄')
                self.metas = []
        return self.metas

    async def link(self, text: str, lang: str) -> str:
        use_vendor()
        import cards
        return cards.link_names(text, await self.load(), LANG_NAMES[lang])


class Pipeline:
    def __init__(self, pool, r, translator, linker, hints: Hints):
        self.pool, self.r, self.translator, self.linker, self.hints = pool, r, translator, linker, hints
        self.down_until: dict[str, float] = {}  # 언어 → 번역을 다시 시도할 시각 (time.monotonic)

    async def translated(self, text_ko: str, lang: str) -> str | None:
        """번역문. 시간 초과·실패·잠시 건너뛰는 중이면 None"""
        if time.monotonic() < self.down_until.get(lang, 0):
            return None
        try:
            out = await asyncio.wait_for(self.translator.translate(text_ko, lang), float(env('TRANSLATE_TIMEOUT', '5')))
        except Exception as e:
            self.down_until[lang] = time.monotonic() + float(env('TRANSLATE_RETRY_AFTER', '30'))
            log.warning('번역 실패 lang=%s → 한국어 원문으로 보냄: %r', lang, e)
            return None
        self.down_until.pop(lang, None)
        return out

    async def handle(self, code: str, text_ko: str) -> None:
        r = self.r
        terms = self.hints.terms(await store.location(r, code))
        text_ko = correct(text_ko.strip(), terms)
        if not text_ko:
            return
        # Luna 번역을 Luna 교정과 동시에 띄움 (이슈 #44). 이 언어 목록은 Luna 를 띄울 언어를 고르는 데만 씀
        # (자막을 보낼 언어는 아래에서 지금처럼 다시 읽음 → 교정을 기다리는 동안 새로 들어온 언어도 받음)
        luna = {}
        if env('TRANSLATE_LUNA', '1') != '0' and hasattr(self.translator, 'luna'):
            luna = {x: asyncio.create_task(self.translator.luna(text_ko, x))
                    for x in await store.listener_langs(r, code) if x != 'ko'}
        # 서버 교정 뒤 GPT-6 Luna 로 한 번 더 (이슈 #37). 측정을 Transcribe 결과로 했으므로 서버 교정이 켜지는 조건과 같게.
        # 실패·3초 초과면 서버 교정 문장 그대로. STT_LUNA=0 이면 끔
        if needs_postcorrect() and env('STT_LUNA', '1') != '0':
            fixed = await luna_correct(text_ko, terms)
            if fixed != text_ko:  # 교정이 문장을 바꿨으면 Luna 번역은 버리고 고친 문장을 Translate 로
                for t in luna.values():
                    t.cancel()
                luna, text_ko = {}, fixed
        seq, ts = await store.next_seq(r, code), iso(now())
        await store.publish(r, store.guide_channel(code), {'type': 'transcript', 'seq': seq, 'textKo': text_ko})
        linked_ko = await self.linker.link(text_ko, 'ko')
        await store.count_cards(r, code, card_ids(linked_ko))  # T-32 언급 카드 (언어와 무관하게 한국어 기준)

        async def one(lang: str) -> None:
            out = None
            if lang in luna:
                try:
                    out = await luna[lang]
                except Exception as e:  # 감싸기·되돌리기에서 난 오류도 지금처럼 Translate 로
                    log.warning('Luna 번역 실패 lang=%s → Translate 로 번역: %r', lang, e)
            if out is None and lang != 'ko':  # Luna 실패·2초 초과·나중에 들어온 언어 → 지금처럼 Translate
                out = await self.translated(text_ko, lang)
            text, shown = (linked_ko, 'ko') if out is None else (await self.linker.link(out, lang), lang)
            await store.publish(r, store.sub_channel(code, lang), {
                'type': 'subtitle', 'seq': seq, 'timestamp': ts, 'textKo': text_ko, 'text': text,
                'lang': shown, 'cardIds': card_ids(text)})

        langs = sorted(await store.listener_langs(r, code))
        results = await asyncio.gather(*(one(x) for x in langs), return_exceptions=True)
        for t in luna.values():  # 그사이 듣는 사람이 나간 언어의 Luna 작업 정리
            t.cancel()
        for lang, res in zip(langs, results):
            if isinstance(res, Exception):  # 한 언어 번역이 실패해도 다른 언어는 나감 → 그 언어는 gap 으로 보임
                log.error('자막 실패 %s seq=%s lang=%s: %r', code, seq, lang, res)


def make_pipeline(pool, r) -> Pipeline:
    return Pipeline(pool, r, make_translator(), Linker(pool), Hints.load())
