"""에러는 모두 {"error": "..."} 한 모양 (deploy/API.md · API 명세서 1.3)"""
import logging

import psycopg
from psycopg_pool import PoolTimeout
from redis.exceptions import RedisError

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger('gunggeum.api')


# AI 호출 한도 (Bedrock Titan 임베딩 계정 한도 · OpenAI 요청 한도). 서버를 키워도 같은 한도라 500 대신 "잠시 후 다시" 안내.
# 12/2 극단 시험: 질문 분당 약 120건에서 botocore ThrottlingException → 관람객에게 500 이 32건 감
THROTTLE_CODES = {'ThrottlingException', 'TooManyRequestsException', 'ServiceQuotaExceededException',
                  'ServiceUnavailableException', 'ModelNotReadyException'}
BUSY_RETRY_AFTER = 10  # 초
BUSY_MESSAGES = {
    'ko': '지금 질문이 많아 답변을 만들지 못했어요. 잠시 후 다시 물어봐 주세요.',
    'en': 'We are receiving a lot of questions right now. Please try again in a moment.',
    'th': 'ขณะนี้มีคำถามจำนวนมาก กรุณาลองใหม่อีกครั้งในอีกสักครู่',
}


def throttled(exc: BaseException) -> str | None:
    """AI 호출 한도 초과면 원인 이름 (로그용), 아니면 None. 다른 예외로 감싸져 올라와도 원인 사슬을 따라가 봄"""
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        code = getattr(exc, 'response', None)
        if isinstance(code, dict):  # botocore ClientError: response['Error']['Code']
            name = code.get('Error', {}).get('Code')
            if name in THROTTLE_CODES:
                return f'aws:{name}'
        if type(exc).__name__ == 'RateLimitError' and type(exc).__module__.startswith('openai'):
            return 'openai:RateLimitError'
        exc = exc.__cause__ or exc.__context__
    return None


def busy_language(language: str | None, text: str) -> str:
    """안내 문구 언어: 앱이 보낸 language, 없으면 글자로 짐작 (태국 문자 → th, 한글 → ko, 그 밖 → en)"""
    if language in BUSY_MESSAGES:
        return language
    if any('\u0e00' <= ch <= '\u0e7f' for ch in text):
        return 'th'
    if any('\uac00' <= ch <= '\ud7a3' for ch in text):
        return 'ko'
    return 'en'


def busy(language: str | None, text: str) -> JSONResponse:
    """503 + Retry-After. 모양은 다른 에러와 같은 {"error": "..."} (문구만 관람객 언어로)"""
    return JSONResponse({'error': BUSY_MESSAGES[busy_language(language, text)]}, status_code=503,
                        headers={'Retry-After': str(BUSY_RETRY_AFTER)})


class ApiError(Exception):
    """핸들러에서 raise ApiError(404, '없는 세션') 처럼 씀"""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def error(code: int, message: str) -> JSONResponse:
    return JSONResponse({'error': message}, status_code=code)


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def api_error(request: Request, exc: ApiError):
        return error(exc.status, exc.message)

    @app.exception_handler(RequestValidationError)
    async def bad_request(request: Request, exc: RequestValidationError):
        errors = exc.errors()
        if any(e.get('type') == 'json_invalid' for e in errors):
            return error(400, '본문이 JSON 이 아닙니다')
        field = next((e['loc'][-1] for e in errors if e.get('loc') and isinstance(e['loc'][-1], str)), 'body')
        return error(400, f'{field} 값을 확인하세요')

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        return error(exc.status_code, '없는 경로' if exc.status_code == 404 else str(exc.detail))

    @app.exception_handler(psycopg.OperationalError)
    @app.exception_handler(PoolTimeout)
    async def db_unavailable(request: Request, exc: Exception):
        log.warning('DB 연결 실패: %s %s %r', request.method, request.url.path, exc)
        return error(503, '서버를 준비 중입니다')

    @app.exception_handler(RedisError)
    async def redis_unavailable(request: Request, exc: RedisError):
        log.warning('Redis 실패: %s %s %r', request.method, request.url.path, exc)
        return error(503, '서버를 준비 중입니다')

    @app.exception_handler(Exception)
    async def server_error(request: Request, exc: Exception):
        log.exception('처리 실패: %s %s', request.method, request.url.path)  # 원인은 로그에만
        return error(500, '답변을 만들지 못했습니다')
