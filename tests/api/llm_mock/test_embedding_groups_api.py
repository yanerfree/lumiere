"""LLM Mock 向量路由：语义分组 / 向量维度 的保存、读回、校验"""
from tests.conftest import create_test_user, make_auth_headers


async def _admin(db_session, username):
    u = await create_test_user(db_session, username=username, role="admin")
    headers, _ = make_auth_headers(u)
    return headers


def _body(r):
    d = r.json()
    return d["data"] if isinstance(d, dict) and "data" in d else d


GROUPS = [
    {"name": "退货退款", "keywords": ["退款", "退货", " 不想要 ", "退款"]},
    {"name": "开具发票", "keywords": ["发票", "抬头", "税号"]},
]


async def test_分组保存读回_清洗关键词_可清空(client, db_session):
    h = await _admin(db_session, "emb_groups_admin")
    await client.post("/api/llm-mock/routes", headers=h, json={"name": "默认", "path": "/embg-a/v1/embeddings"})
    r = await client.post("/api/llm-mock/routes", headers=h, json={
        "name": "向量", "path": "/embg-b/v1/embeddings", "responseType": "embedding",
        "embeddingGroups": GROUPS, "embeddingDim": 256,
    })
    assert r.status_code == 201, r.text
    got = _body(r)
    assert got["embeddingDim"] == 256
    # 关键词去空格、去重
    assert got["embeddingGroups"][0]["keywords"] == ["退款", "退货", "不想要"]

    rid = got["id"]
    # 清空分组 = 回到原来的行为
    ru = await client.put(f"/api/llm-mock/routes/{rid}", headers=h, json={"embeddingGroups": None, "embeddingDim": None})
    assert ru.status_code == 200, ru.text
    assert _body(ru)["embeddingGroups"] is None and _body(ru)["embeddingDim"] is None


async def test_分组校验_重名_空关键词_维度越界(client, db_session):
    h = await _admin(db_session, "emb_groups_bad_admin")
    await client.post("/api/llm-mock/routes", headers=h, json={"name": "默认", "path": "/embv-a/v1/embeddings"})
    base = {"name": "向量", "path": "/embv-b/v1/embeddings", "responseType": "embedding"}
    dup = await client.post("/api/llm-mock/routes", headers=h, json={
        **base, "embeddingGroups": [{"name": "x", "keywords": ["a"]}, {"name": "x", "keywords": ["b"]}]})
    assert dup.status_code == 422
    empty = await client.post("/api/llm-mock/routes", headers=h, json={
        **base, "embeddingGroups": [{"name": "x", "keywords": ["  "]}]})
    assert empty.status_code == 422
    big = await client.post("/api/llm-mock/routes", headers=h, json={**base, "embeddingDim": 99999})
    assert big.status_code == 422
