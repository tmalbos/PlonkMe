from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from src.i18n.lang import t


class LocalizedHTTPException(HTTPException):
    def __init__(self, status_code: int, key: str, *, diagnostic: str = "", **params: Any) -> None:
        super().__init__(status_code, detail=diagnostic or key)
        self.key = key
        self.params = params
        self.diagnostic = diagnostic

    async def message(self) -> str:
        return await t(f"api_errors.{self.key}", **self.params)


async def localized_http_exception_handler(
    _request: Request, exc: LocalizedHTTPException
) -> JSONResponse:
    message = await exc.message()
    body = {"detail": message, "message": message}
    if exc.diagnostic:
        body["diagnostic"] = exc.diagnostic
    return JSONResponse(body, status_code=exc.status_code, headers=exc.headers)
