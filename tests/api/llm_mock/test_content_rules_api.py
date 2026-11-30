"""LLM Mock 对话路由：按内容规则回复 的保存、读回、校验"""
from tests.conftest import create_test_user, make_auth_headers


async def _admin(db_session, username):
    u = await create_test_user(db_session, username=username, role="admin")
    headers, _ = make_auth_headers(u)
    return headers


def _body(r):
    d = r.json()
    return d["data"] if isinstance(d, dict) and "data" in d else d


RULES = [
    {"name": "退款", "scope": "last_user", "type": "keywords", "keywords": ["退款", " 退货 ", "退款"], "reply": "走退货流程"},
    {"name": "查订单", "scope": "all", "type": "regex", "pattern": r"订单\s*(\w+)", "reply": '{"order": "{{1}}"}',
     "extracts": [{"var": "uid", "keyword": "张三", "scope": "system"}]},
]


async def test_规则保存读回_保持顺序_可清空(client, db_session):
    h = await _admin(db_session, "rules_admin")
    await client.post("/api/llm-mock/routes", headers=h, json={"name": "默认", "path": "/rules-a/v1/chat/completions"})
    r = await client.post("/api/llm-mock/routes", headers=h, json={
        "name": "对话", "path": "/rules-b/v1/chat/completions", "contentRules": RULES})
    assert r.status_code == 201, r.text
    got = _body(r)
    assert [x["name"] for x in got["contentRules"]] == ["退款", "查订单"]
    assert got["contentRules"][0]["keywords"] == ["退款", "退货"]       # 去空格去重
    assert got["contentRules"][1]["extracts"][0]["var"] == "uid"

    # 调换顺序后读回的顺序跟着变
    rid = got["id"]
    ru = await client.put(f"/api/llm-mock/routes/{rid}", headers=h, json={"contentRules": list(reversed(RULES))})
    assert ru.status_code == 200, ru.text
    assert [x["name"] for x in _body(ru)["contentRules"]] == ["查订单", "退款"]

    cleared = await client.put(f"/api/llm-mock/routes/{rid}", headers=h, json={"contentRules": None})
    assert cleared.status_code == 200 and _body(cleared)["contentRules"] is None


async def test_规则校验_坏正则_空关键词_重名变量(client, db_session):
    h = await _admin(db_session, "rules_bad_admin")
    await client.post("/api/llm-mock/routes", headers=h, json={"name": "默认", "path": "/rulesv-a/v1/chat/completions"})
    base = {"name": "对话", "path": "/rulesv-b/v1/chat/completions"}
    for bad in (
        [{"type": "regex", "pattern": "(未闭合", "reply": "x"}],
        [{"type": "keywords", "keywords": [], "reply": "x"}],
        [{"type": "keywords", "keywords": ["a"], "reply": "x", "extracts": [
            {"var": "x", "keyword": "k"}, {"var": "x", "keyword": "k"}]}],
        [{"type": "nope", "keywords": ["a"], "reply": "x"}],
    ):
        r = await client.post("/api/llm-mock/routes", headers=h, json={**base, "contentRules": bad})
        assert r.status_code == 422, (bad, r.text)
