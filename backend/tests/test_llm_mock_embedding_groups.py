"""LLM Mock 向量接口：按关键词分组返回相似向量（需求原文的 7 条逐条盯）"""
import math

from app.services import llm_mock_engine as engine

GROUPS = [
    {"name": "退货退款", "keywords": ["退款", "退货", "不想要", "尺码不对"]},
    {"name": "开具发票", "keywords": ["发票", "抬头", "税号"]},
]


def _route(**kw):
    base = {
        "status_code": 200, "response_type": "embedding", "response_mode": "default",
        "response_body": "", "model_mode": "follow_request", "custom_model": None,
        "token_mode": "auto", "response_headers": None,
        "embedding_groups": GROUPS, "embedding_dim": None,
    }
    base.update(kw)
    return base


def _embed(texts, **route_kw):
    body, _ = engine.build_embeddings_response(_route(**route_kw), {"model": "text-embedding-3-small", "input": texts})
    return [d["embedding"] for d in body["data"]]


def _cos(a, b):
    return sum(x * y for x, y in zip(a, b)) / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def test_同组两句话相似度稳定高于095():
    for _ in range(20):  # 扰动是随机的，多跑几次确认每次都稳
        a, b = _embed(["我买的鞋子尺码不对，想退款", "我要退货"])
        assert _cos(a, b) >= 0.95


def test_不同组相似度接近0():
    for _ in range(20):
        a, b = _embed(["我买的鞋子尺码不对，想退款", "我要开发票"])
        assert abs(_cos(a, b)) < 0.05


def test_同组向量允许有极小随机扰动():
    a, b = _embed(["退款", "退款"])
    assert a != b and _cos(a, b) > 0.99


def test_没命中任何组走原来的方式():
    # 原逻辑：按字面确定性向量，同一句话永远同一个向量
    a1, = _embed(["今天天气不错"])
    a2, = _embed(["今天天气不错"])
    assert a1 == a2
    hit, = _embed(["退款"])
    assert abs(_cos(a1, hit)) < 0.5   # 没被硬塞进某个组
    # 没配分组 = 和原来完全一样
    off, = _embed(["退款"], embedding_groups=None)
    assert off == _embed(["退款"], embedding_groups=[])[0]


def test_维度可配_默认1536():
    assert len(_embed(["退款"])[0]) == 1536
    assert len(_embed(["退款"], embedding_dim=256)[0]) == 256
    assert len(_embed(["今天天气"], embedding_dim=256)[0]) == 256
    # 请求里明写 dimensions 优先于路由上的配置
    body, _ = engine.build_embeddings_response(_route(embedding_dim=256), {"input": "退款", "dimensions": 64})
    assert len(body["data"][0]["embedding"]) == 64


def test_关键词不分大小写且一句话命中多组时先到先得():
    a, b = _embed(["Please REFUND", "ok"], embedding_groups=[{"name": "g", "keywords": ["refund"]}])
    assert _cos(a, _embed(["REFUND again"], embedding_groups=[{"name": "g", "keywords": ["refund"]}])[0]) > 0.99
    x, y = _embed(["退款还要开发票", "我要退货"])
    assert _cos(x, y) >= 0.95   # 两个组都命中 → 归第一个组（退货退款）
