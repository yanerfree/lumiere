from __future__ import annotations

import uuid
from datetime import datetime

from typing import Literal

from pydantic import Field, field_validator

from app.schemas.common import BaseSchema


# ───── Mock Route Schemas ─────

class EmbeddingGroup(BaseSchema):
    """向量接口的一个「语义组」：输入里含组内任一关键词，就回这一组的固定向量。"""
    name: str = Field(min_length=1, max_length=50)
    keywords: list[str] = Field(min_length=1, max_length=100)

    @field_validator("name", mode="before")
    @classmethod
    def _strip_name(cls, v):
        return v.strip() if isinstance(v, str) else v

    @field_validator("keywords", mode="after")
    @classmethod
    def _clean_keywords(cls, v):
        out = []
        for k in v:
            k = (k or "").strip()
            if k and k not in out:
                out.append(k)
        if not out:
            raise ValueError("每个语义组至少要有一个关键词")
        return out


def _check_groups(groups):
    if groups is None:
        return groups
    if len(groups) > 50:
        raise ValueError("语义组最多 50 个")
    names = [g.name for g in groups]
    if len(set(names)) != len(names):
        raise ValueError("语义组名称不能重复（名称决定这一组的向量）")
    return groups


class ContentExtract(BaseSchema):
    """「按名字找编号」：找含某关键词的那一行，取这行里的某个值，起个变量名给回复用。"""
    var: str = Field(min_length=1, max_length=40)
    keyword: str = Field(max_length=200)
    scope: Literal["last_user", "system", "all"] | None = None   # 不填 = 跟规则的「看哪一段」一致
    pattern: str | None = Field(default=None, max_length=500)    # 不填 = 取关键词后面第一个带数字的词


class ContentRule(BaseSchema):
    """一条「按内容回复」规则：匹配条件 + 回复内容。顺序 = 在列表里的先后。"""
    name: str = Field(default="", max_length=50)
    enabled: bool = True
    scope: Literal["last_user", "system", "all"] = "last_user"
    type: Literal["keywords", "regex", "intent"] = "keywords"
    keywords: list[str] = Field(default_factory=list, max_length=100)
    pattern: str | None = Field(default=None, max_length=500)
    reply: str = Field(default="", max_length=20000)
    fallback: str = Field(default="", max_length=20000)   # 意图分类：一个意图都没命中时回什么
    extracts: list[ContentExtract] = Field(default_factory=list)

    @field_validator("keywords", mode="after")
    @classmethod
    def _clean_kw(cls, v):
        out = []
        for k in v:
            k = (k or "").strip()
            if k and k not in out:
                out.append(k)
        return out


def _check_rules(rules):
    if rules is None:
        return rules
    from app.services.llm_mock_rules import validate_rules
    validate_rules([r.model_dump() for r in rules])
    return rules


class MockRouteCreate(BaseSchema):
    name: str = Field(max_length=100)
    method: str = Field(default="POST", max_length=10)
    path: str = Field(default="/v1/chat/completions", max_length=500)
    enabled: bool = True
    delay_ms: int = Field(default=0, ge=0)
    status_code: int = Field(default=200)
    response_format: str = Field(default="json")
    preset_mode: str | None = None
    response_mode: str = Field(default="default")
    finish_reason: str = Field(default="stop")
    response_body: str = "This is a mock response from the LLM Mock service."
    token_mode: str = Field(default="auto")
    custom_prompt_tokens: int | None = None
    custom_completion_tokens: int | None = None
    model_mode: str = Field(default="follow_request")
    custom_model: str | None = None
    response_headers: dict | None = None
    sse_chunk_delay_ms: int = Field(default=50, ge=0)
    sse_chunk_size: int = Field(default=1, ge=1, le=4096)
    stream_mode: str = Field(default="auto", pattern="^(auto|force_stream|force_json)$")
    response_type: str = Field(default="text")
    tool_calls: list | None = None
    # 智能应答：默认关，开了才由请求里的指令决定行为（见 llm_mock_smart.py）
    smart_enabled: bool = False
    smart_role: str = Field(default="auto", pattern="^(auto|upstream|checker)$")
    smart_body_marker: str | None = Field(default=None, max_length=200)
    # 认证：默认 none（不拦）。开了才校验请求头。跟「协议 Mock」同一套，值不做格式校验。
    auth_type: str = Field(default="none")
    auth_config: dict | None = None
    embedding_groups: list[EmbeddingGroup] | None = None
    embedding_dim: int | None = Field(default=None, ge=1, le=4096)
    content_rules: list[ContentRule] | None = None

    @field_validator("embedding_groups")
    @classmethod
    def _groups_ok(cls, v):
        return _check_groups(v)

    @field_validator("content_rules")
    @classmethod
    def _rules_ok(cls, v):
        return _check_rules(v)


class MockRouteUpdate(BaseSchema):
    name: str | None = None
    method: str | None = None
    path: str | None = None
    enabled: bool | None = None
    delay_ms: int | None = None
    status_code: int | None = None
    response_format: str | None = None
    preset_mode: str | None = Field(default=None)
    response_mode: str | None = None
    finish_reason: str | None = None
    response_body: str | None = None
    token_mode: str | None = None
    custom_prompt_tokens: int | None = None
    custom_completion_tokens: int | None = None
    model_mode: str | None = None
    custom_model: str | None = None
    response_headers: dict | None = None
    sse_chunk_delay_ms: int | None = None
    sse_chunk_size: int | None = Field(default=None, ge=1, le=4096)
    stream_mode: str | None = Field(default=None, pattern="^(auto|force_stream|force_json)$")
    response_type: str | None = None
    tool_calls: list | None = None
    smart_enabled: bool | None = None
    smart_role: str | None = Field(default=None, pattern="^(auto|upstream|checker)$")
    smart_body_marker: str | None = Field(default=None, max_length=200)
    auth_type: str | None = None
    auth_config: dict | None = None
    embedding_groups: list[EmbeddingGroup] | None = None
    embedding_dim: int | None = Field(default=None, ge=1, le=4096)
    content_rules: list[ContentRule] | None = None

    @field_validator("embedding_groups")
    @classmethod
    def _groups_ok(cls, v):
        return _check_groups(v)

    @field_validator("content_rules")
    @classmethod
    def _rules_ok(cls, v):
        return _check_rules(v)


class MockRouteResponse(BaseSchema):
    id: uuid.UUID
    name: str
    method: str
    path: str
    enabled: bool
    locked: bool
    sort_order: int
    # 内置套件标记 —— 只读，不在 Create/Update 里开口子：
    # 能自己贴「我是内置」的标签，这个标签就不再说明任何事。
    builtin: bool = False
    category: str | None = None
    purpose: str | None = None
    usage_hint: str | None = None
    delay_ms: int
    status_code: int
    response_format: str
    preset_mode: str | None
    response_mode: str
    finish_reason: str
    response_body: str
    token_mode: str
    custom_prompt_tokens: int | None
    custom_completion_tokens: int | None
    model_mode: str
    custom_model: str | None
    response_headers: dict | None
    sse_chunk_delay_ms: int
    sse_chunk_size: int
    stream_mode: str
    response_type: str
    tool_calls: list | None
    smart_enabled: bool
    smart_role: str
    smart_body_marker: str | None
    auth_type: str
    auth_config: dict | None
    embedding_groups: list[dict] | None = None
    embedding_dim: int | None = None
    content_rules: list[dict] | None = None
    hit_count: int
    last_hit_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# ───── Mock Request Log Schemas ─────

class MockLogResponse(BaseSchema):
    id: uuid.UUID
    route_id: uuid.UUID | None
    timestamp: datetime
    method: str
    path: str
    caller: str | None
    ip: str | None
    status_code: int
    request_model: str | None
    response_model: str | None
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    finish_reason: str | None
    # 智能应答判定（没开智能应答时为 null）
    smart_meta: dict | None = None
    match_ms: float
    first_byte_ms: float
    body_ms: float
    total_ms: float

    model_config = {"from_attributes": True}


class MockLogDetailResponse(MockLogResponse):
    request_headers: dict | None
    request_body: dict | None
    response_body: str | None
    response_headers_out: dict | None


# ───── Mock Config / Status Schemas ─────

class MockServiceStatus(BaseSchema):
    running: bool
    port: int
    capture_enabled: bool
    routes_count: int
    routes_enabled: int
    total_requests: int


class MockServiceConfig(BaseSchema):
    port: int = 28100
    capture_enabled: bool = True
    max_log_count: int = 1000
    listen_host: str = "0.0.0.0"


# ───── Reorder ─────

class ReorderItem(BaseSchema):
    id: uuid.UUID
    sort_order: int


class ReorderRequest(BaseSchema):
    items: list[ReorderItem]
