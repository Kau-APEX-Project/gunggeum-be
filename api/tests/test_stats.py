"""운영자 집계 조회 API (방문 집계 · 해설 세션 집계)"""
from datetime import datetime, timedelta

import pytest

from app.settings import KST, now

ADMIN = {'Authorization': 'Bearer test-admin'}
GJ, GH = 'place:geunjeongjeon-hall', 'place:gyeonghoeru-pavilion'


@pytest.fixture
def admin_on(monkeypatch):
    monkeypatch.setenv('ADMIN_TOKEN', 'test-admin')


@pytest.fixture
def visits(sql):
    """오늘·어제·40일 전 집계. 근정전이 경회루보다 많음"""
    today = now().date()
    y, old = today - timedelta(days=1), today - timedelta(days=40)
    sql.execute('insert into visit_stat values '
                "(%s, %s, 'en', 'stamp', 5), (%s, %s, 'en', 'audio', 3), (%s, %s, 'th', 'stamp', 2), "
                "(%s, %s, 'en', 'stamp', 4), (%s, %s, 'ko', 'audio', 1), "
                "(%s, %s, 'en', 'stamp', 100)",
                (today, GJ, today, GJ, today, GJ, y, GH, y, GJ, old, GJ))
    return today, y, old


def get(client, path, **params):
    return client.get(f'/api/admin/stats/{path}', headers=ADMIN, params=params)


@pytest.mark.parametrize('path', ['visits', 'sessions'])
def test_stats_need_admin_token(client, admin_on, path, monkeypatch):
    assert client.get(f'/api/admin/stats/{path}').status_code == 401
    assert client.get(f'/api/admin/stats/{path}', headers={'Authorization': 'Bearer nope'}).status_code == 401
    monkeypatch.setenv('GUIDE_ACCESS_CODE', 'palace-2026')  # 가이드 접근 코드로는 못 봄
    assert client.get(f'/api/admin/stats/{path}', headers={'Authorization': 'Bearer palace-2026'}).status_code == 401
    monkeypatch.delenv('ADMIN_TOKEN')
    assert get(client, path).status_code == 403


def test_visits_default_by_poi_last_30_days(client, admin_on, visits):
    today, y, old = visits
    r = get(client, 'visits').json()
    assert r['from'] == (today - timedelta(days=29)).isoformat() and r['to'] == today.isoformat()
    assert r['by'] == ['poiId']
    assert r['rows'] == [{'poiId': GJ, 'count': 11}, {'poiId': GH, 'count': 4}]  # 많은 순, 40일 전 100 은 빠짐
    assert r['total'] == {'all': 15, 'audio': 4, 'stamp': 11}


def test_visits_group_and_filter(client, admin_on, visits):
    today, y, old = visits
    r = get(client, 'visits', by='date,lang').json()
    assert r['rows'] == [  # 날짜순, 같은 날은 많은 순
        {'date': y.isoformat(), 'lang': 'en', 'count': 4}, {'date': y.isoformat(), 'lang': 'ko', 'count': 1},
        {'date': today.isoformat(), 'lang': 'en', 'count': 8}, {'date': today.isoformat(), 'lang': 'th', 'count': 2}]

    r = get(client, 'visits', poiId=GJ, event='stamp', by='lang,poi').json()
    assert r['by'] == ['poiId', 'lang']  # 순서는 date · poi · lang · event 로 맞춤
    assert r['rows'] == [{'poiId': GJ, 'lang': 'en', 'count': 5}, {'poiId': GJ, 'lang': 'th', 'count': 2}]
    assert r['filters'] == {'poiId': GJ, 'lang': None, 'event': 'stamp'} and r['total']['all'] == 7

    r = get(client, 'visits', by='', **{'from': old.isoformat(), 'to': today.isoformat()}).json()
    assert r['rows'] == [] and r['total'] == {'all': 115, 'audio': 4, 'stamp': 111}  # 기간 넓히면 40일 전 포함

    r = get(client, 'visits', lang='th', **{'from': (today + timedelta(days=1)).isoformat(), 'to': (today + timedelta(days=2)).isoformat()}).json()
    assert r['rows'] == [] and r['total'] == {'all': 0, 'audio': 0, 'stamp': 0}


def test_visits_csv(client, admin_on, visits):
    today, y, _ = visits
    r = get(client, 'visits', by='date,poi', format='csv')
    assert r.status_code == 200 and r.headers['content-type'].startswith('text/csv')
    assert f'visits_{today - timedelta(days=29):%Y%m%d}-{today:%Y%m%d}.csv' in r.headers['content-disposition']
    assert r.text.lstrip('﻿').splitlines() == [
        'date,poiId,count', f'{y},{GH},4', f'{y},{GJ},1', f'{today},{GJ},10']


@pytest.mark.parametrize('params', [
    {'by': 'ip'}, {'by': 'poi,user'}, {'lang': 'fr'}, {'event': 'enter'}, {'poiId': 'a b'}, {'format': 'xlsx'},
    {'from': '2026-12-05', 'to': '2026-12-01'}, {'from': '2025-01-01', 'to': '2026-12-01'}, {'from': '12/01'}])
def test_visits_bad_params(client, admin_on, params):
    assert get(client, 'visits', **params).status_code == 400


def test_session_stats(client, admin_on, sql):
    today = now().date()
    started = datetime.combine(today, datetime.min.time(), KST) + timedelta(hours=10)
    sql.execute("insert into live_session (code, title, guide_name, guide_token_hash, consent, status, started_at, peak_participants) values "
                "('GB-1001', '근정전 해설', '김해설', 'h', true, 'ended', %s, 12), "
                "('GB-1002', null, '이해설', 'h', true, 'ended', %s, 5), "
                "('GB-1003', null, null, 'h', true, 'live', %s, 0), "
                "('GB-1004', null, null, 'h', true, 'ended', %s, 9)",
                (started, started - timedelta(days=1), started, started - timedelta(days=60)))
    sql.execute("insert into session_language values ('GB-1001', 'en', 8), ('GB-1001', 'th', 4), ('GB-1002', 'en', 5), ('GB-1004', 'en', 9)")

    r = get(client, 'sessions').json()
    y = (today - timedelta(days=1)).isoformat()
    assert r['days'] == [
        {'date': y, 'sessions': 1, 'ended': 1, 'peakListeners': 5, 'languages': {'en': 5}},
        {'date': today.isoformat(), 'sessions': 2, 'ended': 1, 'peakListeners': 12, 'languages': {'en': 8, 'th': 4}}]
    assert r['total'] == {'sessions': 3, 'ended': 2, 'peakListeners': 17, 'languages': {'en': 13, 'th': 4}}
    body = str(r)
    assert '김해설' not in body and 'GB-1001' not in body and '근정전 해설' not in body  # 개인·세션 식별 정보는 안 나감

    assert get(client, 'sessions', **{'from': '2026-12-05', 'to': '2026-12-01'}).status_code == 400
