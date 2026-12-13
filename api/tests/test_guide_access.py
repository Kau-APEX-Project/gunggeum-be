"""해설사 접근 코드 재발급 · 1회용 초대 코드(QR) (운영자 API)"""
import pytest

ADMIN = {'Authorization': 'Bearer test-admin', 'X-Admin-Name': 'ippo'}


@pytest.fixture(autouse=True)
def admin_on(monkeypatch):
    monkeypatch.setenv('ADMIN_TOKEN', 'test-admin')


def create(client, code):
    return client.post('/api/sessions', json={'consent': True, 'accessCode': code})


def test_needs_admin_token(client):
    assert client.get('/api/admin/guide-access-code').status_code == 401
    assert client.post('/api/admin/guide-access-code/rotate').status_code == 401
    assert client.post('/api/admin/guide-invites').status_code == 401


def test_status_follows_env_until_rotated(client, monkeypatch):
    assert client.get('/api/admin/guide-access-code', headers=ADMIN).json() == \
        {'enabled': False, 'source': 'none', 'updatedAt': None, 'updatedBy': None}
    monkeypatch.setenv('GUIDE_ACCESS_CODE', 'palace-2026')
    assert client.get('/api/admin/guide-access-code', headers=ADMIN).json()['source'] == 'env'


def test_rotate_replaces_env_code(client, monkeypatch, sql):
    monkeypatch.setenv('GUIDE_ACCESS_CODE', 'palace-2026')
    r = client.post('/api/admin/guide-access-code/rotate', headers=ADMIN)
    assert r.status_code == 200
    code = r.json()['code']
    assert len(code) == 11 and code[5] == '-' and r.json()['updatedBy'] == 'ippo'

    # 서버엔 해시만
    row = sql.execute('select code_hash from guide_access').fetchone()
    assert code not in row['code_hash'] and row['code_hash'].startswith('scrypt-n$')

    s = client.get('/api/admin/guide-access-code', headers=ADMIN).json()
    assert (s['enabled'], s['source'], s['updatedBy']) == (True, 'issued', 'ippo') and 'code' not in s

    assert create(client, 'palace-2026').status_code == 403  # 예전 .env 코드는 이제 안 됨
    assert create(client, code).status_code == 201
    assert create(client, f'  {code} ').status_code == 201   # 앞뒤 공백은 무시

    # 다시 발급하면 이전 코드는 바로 못 씀
    code2 = client.post('/api/admin/guide-access-code/rotate', headers=ADMIN).json()['code']
    assert code2 != code
    assert create(client, code).status_code == 403
    assert create(client, code2).status_code == 201


def test_rotate_with_chosen_code(client):
    assert client.post('/api/admin/guide-access-code/rotate', headers=ADMIN, json={'code': 'short'}).status_code == 400
    assert client.post('/api/admin/guide-access-code/rotate', headers=ADMIN, json={'code': 'demo-1218-ok'}).json()['code'] == 'demo-1218-ok'
    assert create(client, 'demo-1218-ok').status_code == 201
    assert create(client, 'demo-1218-no').status_code == 403


def test_invite_is_single_use(client):
    client.post('/api/admin/guide-access-code/rotate', headers=ADMIN)
    r = client.post('/api/admin/guide-invites', headers=ADMIN, json={'minutes': 10})
    assert r.status_code == 201
    inv = r.json()
    assert inv['invite'].startswith('gi_') and inv['createdBy'] == 'ippo'
    assert inv['url'] == f"https://example.test/#invite={inv['invite']}"

    assert create(client, inv['invite']).status_code == 201
    assert create(client, inv['invite']).status_code == 403   # 두 번째는 안 됨
    assert create(client, 'gi_made-up').status_code == 403


def test_invite_expires(client, monkeypatch):
    from app import store
    client.post('/api/admin/guide-access-code/rotate', headers=ADMIN)
    inv = client.post('/api/admin/guide-invites', headers=ADMIN, json={'minutes': 1}).json()['invite']
    from app.routes.guide_access import invite_key
    import asyncio

    async def ttl():
        r = store.make_redis()
        try:
            t = await r.ttl(invite_key(inv))
            await r.delete(invite_key(inv))  # 시간이 다 된 것처럼
            return t
        finally:
            await r.aclose()
    assert 0 < asyncio.run(ttl()) <= 60
    assert create(client, inv).status_code == 403


def test_invite_needs_consent_before_use(client):
    """동의 없이 보낸 요청이 초대 코드를 써 버리지 않음"""
    client.post('/api/admin/guide-access-code/rotate', headers=ADMIN)
    inv = client.post('/api/admin/guide-invites', headers=ADMIN).json()['invite']
    assert client.post('/api/sessions', json={'consent': False, 'accessCode': inv}).status_code == 400
    assert create(client, inv).status_code == 201


def test_invite_qr_png(client):
    r = client.post('/api/admin/guide-invites', headers=ADMIN, params={'format': 'png'})
    assert r.status_code == 201 and r.headers['content-type'] == 'image/png'
    assert r.content[:8] == b'\x89PNG\r\n\x1a\n' and r.headers['cache-control'] == 'no-store'
    assert 'x-invite-expires-at' in r.headers


@pytest.mark.parametrize('minutes', [0, 1441])
def test_invite_minutes_range(client, minutes):
    assert client.post('/api/admin/guide-invites', headers=ADMIN, json={'minutes': minutes}).status_code == 400


def test_no_code_configured_accepts_anything(client):
    """접근 코드가 하나도 없으면 이 기능 전처럼 무엇을 넣든 통과 (gi_ 로 시작해도)"""
    assert create(client, 'gi_anything-goes').status_code == 201
    assert create(client, '').status_code == 201


def test_issued_code_ignores_case_and_hyphen(client):
    code = client.post('/api/admin/guide-access-code/rotate', headers=ADMIN).json()['code']
    for typed in (code.lower(), code.replace('-', ''), f' {code[:5]} {code[6:]} '.lower()):
        assert create(client, typed).status_code == 201
    assert create(client, code[:-1]).status_code == 403


def test_chosen_code_is_exact(client):
    client.post('/api/admin/guide-access-code/rotate', headers=ADMIN, json={'code': 'Demo-1218-ok'})
    assert create(client, 'Demo-1218-ok').status_code == 201
    assert create(client, 'demo-1218-ok').status_code == 403


def test_invite_comes_back_when_session_fails(client, monkeypatch):
    """초대 코드를 쓴 뒤 세션 저장이 실패하면 초대 코드를 되돌림 (남은 시간 그대로)"""
    from app import store
    client.post('/api/admin/guide-access-code/rotate', headers=ADMIN)
    inv = client.post('/api/admin/guide-invites', headers=ADMIN).json()['invite']

    async def boom(*a, **k):
        raise RuntimeError('redis down')
    original = store.init_session
    monkeypatch.setattr(store, 'init_session', boom)
    with pytest.raises(RuntimeError):
        create(client, inv)
    monkeypatch.setattr(store, 'init_session', original)
    assert create(client, inv).status_code == 201
    assert create(client, inv).status_code == 403
