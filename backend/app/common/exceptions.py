"""
自定义业务异常与四层全局异常处理器模块

大白话理解“全局异常处理”：
- 没有全局异常处理时，Service 层遇到“密码错 / 时段冲突”得层层 return 错误字典给路由层，代码啰嗦且容易漏；
- 有了全局异常处理后，代码里任何地方只要直接 `raise BusinessException("该时段已预约")`，
  FastAPI 会自动把异常交给这里统一拦截，打包成标准的 {"code": ..., "message": ..., "data": null} 返回给前端！

4 层拦截分工（注册顺序：越具体的异常越靠前，兜底 Exception 放最后）：
1. BusinessException      -> 我们自己主动抛的业务错误（如密码错、余额不足、时段冲突）
2. StarletteHTTPException -> HTTP 协议错误（401 未登录、403 无权限、404 路径不存在、405 方法不对）
3. RequestValidationError -> Pydantic 参数校验失败（422 少传必填字段、超过 72 字节等）
4. Exception              -> 兜底捕获一切未预料到的代码 Bug（500，后端记日志，对外隐藏堆栈防泄密）
"""

import logging

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.common.response import Response

# 复用 Uvicorn 的错误日志器，确保未捕获的 500 异常堆栈能在后端终端完整打印，方便排错
logger = logging.getLogger("uvicorn.error")


class BusinessException(Exception):
    """
    自定义业务异常类（继承 Python 内置 Exception）。
    使用场景：账号密码错误、账号已存在、预约时段冲突等“预期内的业务规则拦截”。
    """

    def __init__(self, message: str, code: int = 400):
        # 提示给前端看的具体原因
        self.message = message
        # 业务错误码（默认 400；权限类可传 403 等）
        self.code = code
        super().__init__(message)


async def business_exception_handler(request: Request, exc: BusinessException) -> JSONResponse:
    """
    第 1 层：处理自定义业务异常。
    说明：HTTP 状态码返回 200，由响应体 JSON 里的 code 字段区分业务失败，
    与课程前端 Axios 响应拦截器的 `if (data.code !== 200)` 逻辑保持一致。
    """
    return JSONResponse(
        status_code=200,
        content=Response.error(code=exc.code, message=exc.message).model_dump(),
    )


async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """
    第 2 层：处理所有 HTTP 异常。
    为什么拦截 StarletteHTTPException 而不是只拦截 fastapi.HTTPException？
    - fastapi.HTTPException 继承自 StarletteHTTPException；
    - 拦截父类后，不仅能接住我们代码里抛的 401/403，连访问不存在的网址（404）或用错 GET/POST（405）
      也会一起转换成统一的 {code, message, data} 格式！
    """
    # 针对常见英文默认提示做友好汉化
    detail = str(exc.detail)
    if exc.status_code == 404 and detail == "Not Found":
        detail = "请求的接口路径不存在"
    elif exc.status_code == 405 and detail == "Method Not Allowed":
        detail = "请求方法不被允许（请检查 GET / POST 是否用错）"

    return JSONResponse(
        status_code=exc.status_code,
        content=Response.error(code=exc.status_code, message=detail).model_dump(),
        # 保留 401 响应可能携带的 WWW-Authenticate 等原始响应头
        headers=getattr(exc, "headers", None),
    )


async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """
    第 3 层：处理 Pydantic 请求参数校验异常（422）。
    把 Pydantic 冗长的原始错误数组整理成人类易读的一句话，方便前端直接弹窗或调试。
    """
    errors = exc.errors()
    if errors:
        first_err = errors[0]
        # loc 通常是 ('body', 'password')，取最后一段字段名拼进提示里
        field_name = ".".join(str(loc) for loc in first_err.get("loc", []) if loc != "body")
        raw_msg = str(first_err.get("msg", "参数格式错误"))
        # 去掉 Pydantic v2 自定义校验器自动加的 "Value error, " 前缀，让中文报错更干净
        clean_msg = raw_msg.removeprefix("Value error, ")
        message = f"参数校验失败（{field_name}）：{clean_msg}" if field_name else f"参数校验失败：{clean_msg}"
    else:
        message = "请求参数校验错误"

    return JSONResponse(
        status_code=422,
        content=Response.error(code=422, message=message).model_dump(),
    )


async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """
    第 4 层（兜底安全网）：捕获一切未预料到的系统异常（如除零错、空指针、数据库断连）。
    核心安全原则：
    - 服务端用 logger.exception 记录完整代码堆栈，方便开发者排查；
    - 对外只返回笼统的“服务器内部错误”，绝不把数据库表结构、文件路径等敏感信息暴露给用户！
    """
    logger.exception("未捕获的服务器内部异常 [%s %s]: %s", request.method, request.url.path, exc)
    return JSONResponse(
        status_code=500,
        content=Response.error(code=500, message="服务器内部错误，请稍后重试").model_dump(),
    )
