import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Index, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.user import Base


class MockRoute(Base):
    __tablename__ = "mock_routes"
    # 运行时按 (method, path) 二元组选路由（_match_route 里 method 大小写不敏感比较），
    # 两条撞上后一条会被永久顶掉、还偶发 —— 所以唯一键就建在这个二元组上，
    # 且对 method 取 upper() 做函数索引，和运行时的比较口径完全对齐（写入侧也统一转大写）。
    __table_args__ = (
        Index("uq_mock_routes_method_path", text("upper(method)"), "path", unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid()
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    method: Mapped[str] = mapped_column(String(10), nullable=False, default="POST")
    path: Mapped[str] = mapped_column(String(500), nullable=False, default="/v1/chat/completions")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    locked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # 内置套件 —— 平台随版本发的那批「开箱即用」路由（app/services/llm_mock_builtin.py）。
    # builtin=True 的在页面上单独成组、默认锁定；自建路由 builtin=False、category 为空。
    # purpose/usage_hint 是**写好的文案**，不是前端从配置反推的句子 ——
    # 反推那版对「正常文本」这类配置只有一句兜底话，几十条长得一样，等于没写。
    builtin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    category: Mapped[str | None] = mapped_column(String(30), nullable=True)
    purpose: Mapped[str | None] = mapped_column(String(200), nullable=True)
    usage_hint: Mapped[str | None] = mapped_column(Text, nullable=True)

    # 基础配置
    delay_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False, default=200)
    response_format: Mapped[str] = mapped_column(String(10), nullable=False, default="json")

    # 响应模式
    preset_mode: Mapped[str | None] = mapped_column(String(50), nullable=True)
    response_mode: Mapped[str] = mapped_column(String(20), nullable=False, default="default")

    # finish_reason
    finish_reason: Mapped[str] = mapped_column(String(30), nullable=False, default="stop")

    # 响应体
    response_body: Mapped[str] = mapped_column(Text, nullable=False, default="This is a mock response from the LLM Mock service.")

    # Token 配置
    token_mode: Mapped[str] = mapped_column(String(10), nullable=False, default="auto")
    custom_prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    custom_completion_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # 模型配置
    model_mode: Mapped[str] = mapped_column(String(20), nullable=False, default="follow_request")
    custom_model: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # 响应头
    response_headers: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    # SSE 配置
    sse_chunk_delay_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    # 每个分片几个字符。对接网关时分片数本身是被验证的指标，逐字符切会跟被对照的 mock 对不上
    sse_chunk_size: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")

    # 流式模式 —— auto 跟随请求的 stream 字段；force_stream 不管请求怎么写都回事件流
    # （测网关 fail-closed：上游对 stream:false 耍赖返流）；force_json 反过来，请求要流也只给整包 JSON
    stream_mode: Mapped[str] = mapped_column(String(20), nullable=False, default="auto")

    # 智能应答 —— 行为由请求里的指令决定（SAY: / MODE:xxx），而不是这张表上的静态配置。
    # 开着的时候接管整条链路：响应内容、状态码、finish_reason、流式这些全部旁路。
    # 关着就是一条老老实实的静态 mock：所有请求都回 response_body。
    # （原来还有一套 match_enabled/match_rules 条件应答，跟这个重复 —— 一条路由上两套
    #  「按请求内容决定回什么」，"这次到底是谁决定了响应"只能靠猜，已在 zz6dropmr 删除。）
    smart_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    # auto（按路径判）/ upstream（被测智能体的上游大模型）/ checker（网关护栏调用的检查模型）
    smart_role: Mapped[str] = mapped_column(String(20), nullable=False, default="auto", server_default="auto")
    # 护栏提示模板里「待检正文」的定位标记，空则用内置默认
    smart_body_marker: Mapped[str | None] = mapped_column(String(200), nullable=True)

    # Tool Calls 配置
    response_type: Mapped[str] = mapped_column(String(20), nullable=False, default="text")
    tool_calls: Mapped[list | None] = mapped_column(JSONB, nullable=True)

    # 认证 —— 默认 none（不拦），开了才在进入应答逻辑之前校验请求头。
    # 和「协议 Mock」（api_mock_routes）同一套：auth_type + auth_config(JSONB)。
    # 支持 bearer / basic / apikey / custom_header / jwt，校验逻辑在 llm_mock_manager._check_auth。
    auth_type: Mapped[str] = mapped_column(String(20), nullable=False, default="none", server_default="none")
    auth_config: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    # 向量接口（/v1/embeddings）：按关键词分组返回相似向量。
    # [{"name": "退货退款", "keywords": ["退款", "退货"]}, ...]；NULL / 空 = 不分组，走原来的逻辑。
    embedding_groups: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    # 路由级向量维度；NULL = 按请求的 dimensions / 模型默认（兜底 1536）
    embedding_dim: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # 对话类路由：按请求内容匹配的回复规则（按顺序、第一条命中的生效；NULL/空 = 不启用）。结构见 llm_mock_rules.py
    content_rules: Mapped[list | None] = mapped_column(JSONB, nullable=True)

    # 统计
    hit_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_hit_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class MockRequestLog(Base):
    __tablename__ = "mock_request_logs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid()
    )
    route_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    # 请求信息
    method: Mapped[str] = mapped_column(String(10), nullable=False)
    path: Mapped[str] = mapped_column(String(500), nullable=False)
    request_headers: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    request_body: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    caller: Mapped[str | None] = mapped_column(String(500), nullable=True)
    ip: Mapped[str | None] = mapped_column(String(50), nullable=True)

    # 响应信息
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    response_body: Mapped[str | None] = mapped_column(Text, nullable=True)
    response_headers_out: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    # 解析字段
    request_model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    response_model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    finish_reason: Mapped[str | None] = mapped_column(String(30), nullable=True)

    # 智能应答判定：这次请求被解析成了什么指令、走的哪种协议形状、stream 实际是什么、
    # 护栏拿到的正文多长、判决是什么。「网关到底把什么喂给了护栏」这个证据就在这里。
    smart_meta: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    # 耗时
    match_ms: Mapped[float] = mapped_column(nullable=False, default=0.0)
    first_byte_ms: Mapped[float] = mapped_column(nullable=False, default=0.0)
    body_ms: Mapped[float] = mapped_column(nullable=False, default=0.0)
    total_ms: Mapped[float] = mapped_column(nullable=False, default=0.0)
