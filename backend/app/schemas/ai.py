"""
AI 大模型对话模块的 Pydantic 请求与响应数据结构（第 20 章）

安全与工程升级（相比原版）：
1. role 严格使用 Literal["user", "assistant"]：禁止前端伪造 "system" 或 "tool" 角色进行 Prompt 注入！
2. 限制单条消息最大长度（4000 字）与单次提交历史条数上限（50 条），防止恶意超大上下文刷爆 Token 费用。
3. 提供明确的 ChatResponse 响应结构，自动生成清晰的 Swagger 接口文档。
"""

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class ChatMessage(BaseModel):
    """单条对话消息（只允许用户或助手两种角色，系统提示词只能由后端统一注入）。"""

    role: Literal["user", "assistant"] = Field(
        ..., description="消息角色：user（用户）或 assistant（AI 助手）"
    )
    content: str = Field(..., min_length=1, max_length=4000, description="消息正文内容")

    @field_validator("content")
    @classmethod
    def validate_not_blank(cls, value: str) -> str:
        """拦截全空格的无效消息，并去掉首尾多余空白。"""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("消息内容不能为空白字符")
        return cleaned


class ChatRequest(BaseModel):
    """AI 多轮对话请求体（POST /api/ai/chat）。"""

    messages: list[ChatMessage] = Field(
        ...,
        min_length=1,
        max_length=50,
        description="按时间顺序排列的对话历史，最后一条应为用户当前提问",
    )


class ChatResponse(BaseModel):
    """AI 对话响应体（含调用工具列表及服务端待确认草案列表）。"""

    reply: str = Field(..., description="大模型生成的 Markdown 格式回复内容")
    model: str = Field(..., description="本次实际调用的大模型名称")
    used_tools: list[str] = Field(
        default_factory=list, description="本轮对话中大模型实际触发的后端工具名称列表"
    )
    pending_actions: list[dict] = Field(
        default_factory=list, description="本轮生成的服务端待确认写操作草案（需用户显式点击确认接口执行）"
    )
