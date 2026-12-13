"""해설사 접근 코드 관리 (운영자 API). 시연·현장 시험 때 서버 .env 를 열어 보지 않아도 되게 함.

  GET  /api/admin/guide-access-code          지금 어떤 코드가 쓰이는지 (켜짐 여부 · 어디서 오는지 · 바꾼 시각/사람). 코드 값은 안 보여 줌
  POST /api/admin/guide-access-code/rotate   새 코드 발급 (응답에서 한 번만 보여 줌, 이후 서버엔 해시만 남음)
  POST /api/admin/guide-invites              1회용 초대 코드 + 참여 링크 (?format=png 면 QR 이미지)

접근 코드 우선순위: DB 에 발급한 코드(guide_access) > 환경 변수 GUIDE_ACCESS_CODE > 없음(검사 안 함, 지금과 같음).
서버가 만든 코드는 대소문자·하이픈을 무시하고 비교, 직접 정한 코드는 그대로 비교.
초대 코드: Redis 에 해시만 저장, 정한 시간(기본 30분)이 지나거나 세션을 한 번 만들면 사라짐.
  해설사는 접근 코드 칸에 초대 코드를 넣어도 됨 → POST /api/sessions 의 accessCode 하나로 둘 다 받음.
  링크는 <PUBLIC_BASE_URL>/#invite=<초대 코드>. '#' 뒤는 브라우저가 서버로 보내지 않아 CloudFront·Nginx 로그에 남지 않음."""
import hashlib
import hmac
import io
import logging
import secrets
from datetime import timedelta
from typing import Awaitable, Callable, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field

from app.deps import db, rds
from app.routes.admin import admin
from app.settings import env, iso, now

log = logging.getLogger('gunggeum.guide_access')
router = APIRouter(prefix='/api/admin', dependencies=[Depends(admin)])

ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'  # 헷갈리는 글자(0·O·1·I) 뺌
INVITE_PREFIX = 'gi_'
SCRYPT = {'n': 2 ** 14, 'r': 8, 'p': 1}


def new_code() -> str:
    """XXXXX-XXXXX (32글자에서 10개 ≈ 50비트)"""
    s = ''.join(secrets.choice(ALPHABET) for _ in range(10))
    return f'{s[:5]}-{s[5:]}'


def normalize(code: str) -> str:
    """서버가 만든 코드(XXXXX-XXXXX)는 대소문자·하이픈·공백을 무시하고 비교 (폰에서 소문자로 쳐도 됨)"""
    return ''.join(code.split()).replace('-', '').upper()


def hash_code(code: str, salt: bytes | None = None, loose: bool = False) -> str:
    """loose = 서버가 만든 코드 → 정규화한 값으로 해시 ('scrypt-n$' 표시). 직접 정한 코드는 그대로 ('scrypt$')"""
    salt = salt or secrets.token_bytes(16)
    text = normalize(code) if loose else code
    return f"{'scrypt-n' if loose else 'scrypt'}${salt.hex()}${hashlib.scrypt(text.encode(), salt=salt, **SCRYPT).hex()}"


def code_matches(code: str, stored: str) -> bool:
    try:
        kind, salt, _h = stored.split('$')
        return hmac.compare_digest(hash_code(code, bytes.fromhex(salt), loose=kind == 'scrypt-n'), stored)
    except (ValueError, UnicodeEncodeError):
        return False


def invite_key(token: str) -> str:
    return 'guide_invite:' + hashlib.sha256(token.encode()).hexdigest()


async def stored_code(pool) -> dict | None:
    async with pool.connection() as c:
        return await (await c.execute('select code_hash, updated_at, updated_by from guide_access where id = 1')).fetchone()


Restore = Callable[[], Awaitable[None]] | None


async def check(pool, r, given: str) -> tuple[bool, Restore]:
    """세션 만들기 때 부름 → (통과 여부, 되돌리기).
    접근 코드가 하나도 설정되지 않았으면 무엇을 넣든 통과 (이 기능 전과 같음, 초대 코드도 쓰지 않음).
    초대 코드면 한 번 쓰고 지움 → 뒤 단계(세션 저장)가 실패하면 되돌리기로 남은 시간만큼 다시 넣음."""
    given = (given or '').strip()
    row = await stored_code(pool)
    expected = env('GUIDE_ACCESS_CODE')
    if not row and not expected:
        return True, None
    if given.startswith(INVITE_PREFIX):
        k = invite_key(given)
        ttl = await r.pttl(k)
        who = await r.getdel(k)
        if who is None:
            return False, None

        async def restore() -> None:
            if ttl > 0:
                await r.set(k, who, px=ttl, nx=True)
        return True, restore
    if row:
        return code_matches(given, row['code_hash']), None
    return hmac.compare_digest(given.encode(), expected.encode()), None


async def access_ok(pool, r, given: str) -> bool:
    return (await check(pool, r, given))[0]


@router.get('/guide-access-code')
async def status(pool=Depends(db)):
    row = await stored_code(pool)
    if row:
        return {'enabled': True, 'source': 'issued', 'updatedAt': iso(row['updated_at']), 'updatedBy': row['updated_by']}
    return {'enabled': bool(env('GUIDE_ACCESS_CODE')), 'source': 'env' if env('GUIDE_ACCESS_CODE') else 'none',
            'updatedAt': None, 'updatedBy': None}


class RotateIn(BaseModel):
    code: str | None = Field(default=None, min_length=8, max_length=100, pattern=r'^\S+$')  # 비우면 서버가 만듦


@router.post('/guide-access-code/rotate')
async def rotate(body: RotateIn | None = None, pool=Depends(db), who: str = Depends(admin)):
    """새 접근 코드를 만들고 이전 코드(.env 값 포함)는 바로 못 쓰게 함. 코드 값은 이 응답에서만 보임"""
    code = body.code if body and body.code and not body.code.startswith(INVITE_PREFIX) else None  # 초대 코드와 헷갈리지 않게
    loose = code is None
    code = code or new_code()
    at = now()
    async with pool.connection() as c:
        await c.execute('insert into guide_access (id, code_hash, updated_at, updated_by) values (1, %s, %s, %s) '
                        'on conflict (id) do update set code_hash = excluded.code_hash, updated_at = excluded.updated_at, '
                        'updated_by = excluded.updated_by', (hash_code(code, loose=loose), at, who))
    log.info('해설사 접근 코드 재발급 by=%s', who)
    return {'code': code, 'updatedAt': iso(at), 'updatedBy': who}


class InviteIn(BaseModel):
    minutes: int = Field(default=30, ge=1, le=1440)  # 이 시간 안에 한 번만 쓸 수 있음


def join_url(token: str) -> str:
    base = (env('GUIDE_INVITE_BASE_URL') or env('PUBLIC_BASE_URL', 'http://localhost:5173')).rstrip('/')
    return f'{base}/#invite={token}'


def qr_png(text: str) -> bytes:
    import segno
    out = io.BytesIO()
    segno.make(text, error='m').save(out, kind='png', scale=8, border=4)
    return out.getvalue()


@router.post('/guide-invites', status_code=201,
             responses={201: {'content': {'image/png': {}}, 'description': 'format=png 면 QR 이미지'}})
async def invite(body: InviteIn | None = None, format: Literal['json', 'png'] = Query('json'),
                 r=Depends(rds), who: str = Depends(admin)):
    minutes = body.minutes if body else 30
    token = INVITE_PREFIX + secrets.token_urlsafe(18)
    await r.set(invite_key(token), who, ex=minutes * 60)
    expires = iso(now() + timedelta(minutes=minutes))
    url = join_url(token)
    log.info('해설사 초대 코드 발급 by=%s minutes=%d', who, minutes)
    if format == 'png':
        return Response(qr_png(url), status_code=201, media_type='image/png',
                        headers={'Cache-Control': 'no-store', 'X-Invite-Expires-At': expires})
    return {'invite': token, 'url': url, 'expiresAt': expires, 'createdBy': who}
