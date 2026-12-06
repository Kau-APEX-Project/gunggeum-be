"""운영자 집계 조회 API: 익명 방문 집계 · 라이브 해설 세션 집계 (운영기관 리포트용).

  GET /api/admin/stats/visits     방문 집계 (기간 · 장소 · 언어 · 사건으로 거르고, 원하는 기준으로 묶어 합계, CSV 가능)
  GET /api/admin/stats/sessions   해설 세션 수 · 최대 동시 청취자 · 언어 분포 (날짜별)

인증은 다른 운영자 API 와 같음 (Authorization: Bearer <ADMIN_TOKEN>).
내보내는 것은 합계 숫자뿐. 해설사 이름 · 가이드 토큰 · 세션 제목 · IP 같은 값은 내보내지 않음."""
import csv
import io
from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response

from app.deps import db
from app.errors import ApiError
from app.routes.admin import admin
from app.settings import now

router = APIRouter(prefix='/api/admin/stats', dependencies=[Depends(admin)])

MAX_DAYS = 366                 # 한 번에 볼 수 있는 기간 (1년)
DEFAULT_DAYS = 30              # from 을 안 주면 to 포함 최근 30일
POI_ID = r'^[\w:.\-]{1,80}$'   # POST /api/stats/visits 와 같은 규칙
# 묶음 기준 → (DB 열, 응답 키). 순서는 응답 행의 키 순서
KEYS = {'date': ('stat_date', 'date'), 'poi': ('poi_id', 'poiId'), 'lang': ('lang', 'lang'), 'event': ('event', 'event')}


def period(start: date | None, end: date | None) -> tuple[date, date]:
    """기본: 오늘까지 최근 30일. 거꾸로거나 1년 넘으면 400"""
    end = end or now().date()
    start = start or end - timedelta(days=DEFAULT_DAYS - 1)
    if start > end:
        raise ApiError(400, 'from 이 to 보다 늦습니다')
    if (end - start).days + 1 > MAX_DAYS:
        raise ApiError(400, f'기간은 최대 {MAX_DAYS}일입니다')
    return start, end


def group_keys(by: str) -> list[str]:
    """'poi,lang' → ['poi', 'lang'] (KEYS 순서로 정렬, 중복 제거). 빈 값이면 전체 합계만"""
    parts = {p.strip() for p in by.split(',') if p.strip()}
    if parts - KEYS.keys():
        raise ApiError(400, 'by 값을 확인하세요 (date · poi · lang · event 중에서 쉼표로)')
    return [k for k in KEYS if k in parts]


@router.get('/visits')
async def visit_stats(start: date | None = Query(default=None, alias='from'),
                      end: date | None = Query(default=None, alias='to'),
                      poi_id: str | None = Query(default=None, alias='poiId', pattern=POI_ID),
                      lang: Literal['en', 'th', 'ko'] | None = None,
                      event: Literal['audio', 'stamp'] | None = None,
                      by: str = 'poi',
                      format: Literal['json', 'csv'] = 'json',
                      pool=Depends(db)):
    """앱이 POST /api/stats/visits 로 쌓은 합계를 꺼내 봄.

    - by: 묶음 기준. date · poi · lang · event 를 쉼표로 (예 `poi,lang`). 비우면 전체 합계만
    - 행 정렬: date 로 묶으면 날짜순, 아니면 많은 순
    - format=csv: 엑셀에서 바로 여는 CSV 파일"""
    start, end = period(start, end)
    keys = group_keys(by)
    where, args = ['stat_date between %s and %s'], [start, end]
    for col, val in (('poi_id', poi_id), ('lang', lang), ('event', event)):
        if val:
            where.append(f'{col} = %s')
            args.append(val)
    cond = ' and '.join(where)
    cols = [KEYS[k][0] for k in keys]
    sql = f'select sum(count)::int as count from visit_stat where {cond}'
    if cols:
        order = 'stat_date, count desc' if 'date' in keys else 'count desc'
        rest = [c for c in cols if c != 'stat_date']
        sql = (f"select {', '.join(cols)}, sum(count)::int as count from visit_stat where {cond} "
               f"group by {', '.join(cols)} order by {', '.join([order, *rest])}")
    async with pool.connection() as c:
        rows = await (await c.execute(sql, args)).fetchall() if cols else []
        totals = await (await c.execute(f'select event, sum(count)::int as n from visit_stat where {cond} group by event',
                                        args)).fetchall()
    out = [{KEYS[k][1]: (x[KEYS[k][0]].isoformat() if k == 'date' else x[KEYS[k][0]]) for k in keys} | {'count': x['count']}
           for x in rows]
    by_event = {'audio': 0, 'stamp': 0} | {x['event']: x['n'] for x in totals}
    total = {'all': sum(by_event.values()), **by_event}

    if format == 'csv':
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator='\r\n')
        head = [KEYS[k][1] for k in keys] + ['count']
        w.writerow(head)
        w.writerows([[r[h] for h in head] for r in out] if keys else [[total['all']]])
        name = f'visits_{start:%Y%m%d}-{end:%Y%m%d}.csv'
        return Response('﻿' + buf.getvalue(), media_type='text/csv; charset=utf-8',  # BOM: 엑셀이 UTF-8 로 읽게
                        headers={'Content-Disposition': f'attachment; filename="{name}"'})
    return {'from': start.isoformat(), 'to': end.isoformat(), 'by': [KEYS[k][1] for k in keys],
            'filters': {'poiId': poi_id, 'lang': lang, 'event': event}, 'total': total, 'rows': out}


@router.get('/sessions')
async def session_stats(start: date | None = Query(default=None, alias='from'),
                        end: date | None = Query(default=None, alias='to'),
                        pool=Depends(db)):
    """라이브 해설 세션 집계 (세션 시작 날짜, KST 기준).

    - sessions: 만든 세션 수 / ended: 끝난 세션 수
    - peakListeners: 세션별 최대 동시 청취자의 합 (끝난 세션만 기록됨)
    - languages: 언어별 최대 동시 청취자의 합"""
    start, end = period(start, end)
    day = "(s.started_at at time zone 'Asia/Seoul')::date"
    async with pool.connection() as c:
        days = await (await c.execute(
            f"select {day} as d, count(*)::int as sessions, count(*) filter (where s.status = 'ended')::int as ended, "
            f'coalesce(sum(s.peak_participants), 0)::int as peak from live_session s '
            f'where {day} between %s and %s group by d order by d', (start, end))).fetchall()
        langs = await (await c.execute(
            f'select {day} as d, l.lang, sum(l.peak_count)::int as n from live_session s '
            f'join session_language l on l.session_code = s.code where {day} between %s and %s group by d, l.lang',
            (start, end))).fetchall()
    by_day: dict[date, dict[str, int]] = {}
    for x in langs:
        by_day.setdefault(x['d'], {})[x['lang']] = x['n']
    rows = [{'date': x['d'].isoformat(), 'sessions': x['sessions'], 'ended': x['ended'],
             'peakListeners': x['peak'], 'languages': dict(sorted(by_day.get(x['d'], {}).items()))} for x in days]
    languages: dict[str, int] = {}
    for x in langs:
        languages[x['lang']] = languages.get(x['lang'], 0) + x['n']
    return {'from': start.isoformat(), 'to': end.isoformat(),
            'total': {'sessions': sum(r['sessions'] for r in rows), 'ended': sum(r['ended'] for r in rows),
                      'peakListeners': sum(r['peakListeners'] for r in rows), 'languages': dict(sorted(languages.items()))},
            'days': rows}
