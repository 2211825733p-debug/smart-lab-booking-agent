"""
统一响应数据结构模块（Response / PageResponse）

为什么要封装统一响应格式？
- 如果每个接口各返回各的格式（有的直接返回列表、有的返回字典、有的报错只返回 detail），
  前端 Axios 拦截器根本没法写一套通用逻辑去判断“成功还是失败”“弹窗提示哪句文案”。
- 统一约定所有 JSON 接口永远返回相同的 3 个顶层字段：{ "code": 状态码, "message": 提示语, "data": 数据 }，
  这样第 08 章前端写 Axios 拦截器时，只要判断 res.code === 200 就能通吃全站所有接口！
"""

from typing import Any, List

from pydantic import BaseModel, Field


class Response(BaseModel):
    """全站统一的接口响应包装类。"""

    # 业务状态码：200 表示成功，400/401/403/404/422/500 等表示各类异常或失败
    code: int
    # 给前端或用户展示的提示信息（例如“登录成功”“账号或密码错误”）
    message: str
    # 实际业务数据：Any 表示可以是字典、Pydantic 模型、列表、PageResponse 或 None
    data: Any = None

    # @classmethod 表示“类方法”：不用先 new 一个对象，直接用 Response.success(...) 就能构造响应，写法很清爽
    @classmethod
    def success(cls, data: Any = None, message: str = "操作成功") -> "Response":
        """构造成功响应：默认 code=200，可按需传入 data 和自定义 message。"""
        return cls(code=200, message=message, data=data)

    @classmethod
    def error(cls, code: int = 500, message: str = "请求失败") -> "Response":
        """构造失败响应：data 固定为 None，只返回错误码和错误提示语。"""
        return cls(code=code, message=message, data=None)


class PageResponse(BaseModel):
    """
    分页列表通用数据结构（后续第 13–19 章查用户/实验室/设备/预约列表都会用到）。
    前端 Element Plus 的 <el-pagination> 组件只需要「当前页数据 list」和「总条数 total」两个字段。
    """

    # 当前页的数据列表
    # 避坑细节：因为字段名恰好也叫 "list"，若类型写内置 list[Any] 容易与字段名冲突，
    # 所以这里用 typing.List[Any]，并用 Field(default_factory=list) 避免多个实例共用同一个空列表
    list: List[Any] = Field(default_factory=list)
    # 数据库中符合条件的总记录数（用来计算总共有多少页）
    total: int = 0
