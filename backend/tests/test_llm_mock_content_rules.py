"""LLM Mock「按内容规则回复」：匹配范围 / 关键词与正则 / 引用请求内容 / JSON 回复 / 没命中走原逻辑"""
import json

import pytest

from app.services import llm_mock_engine as engine
from app.services import llm_mock_rules as rules

BASE = {
    "status_code": 200, "response_type": "text", "response_mode": "default",
    "response_body": "默认回复", "model_mode": "follow_request", "custom_model": None,
    "token_mode": "auto", "response_headers": None, "finish_reason": "stop",
}


def _route(content_rules):
    return {**BASE, "content_rules": content_rules}


def _req(user, system=None, **extra):
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": user}]
    return {"model": "gpt-4o", "messages": msgs, **extra}


def _reply(route, req):
    eff, meta = rules.apply_content_rules(route, req)
    body, _ = engine.build_response_json(eff, req)
    return body["choices"][0]["message"]["content"], meta["contentRule"]


def test_关键词命中_第一条命中的生效():
    r = _route([
        {"type": "keywords", "keywords": ["退款", "退货"], "reply": "走退货流程"},
        {"type": "keywords", "keywords": ["退款"], "reply": "不该走到这条"},
    ])
    text, meta = _reply(r, _req("我想退款"))
    assert text == "走退货流程" and meta["hit"] and meta["index"] == 1


def test_没命中就走路由原来的回复():
    r = _route([{"type": "keywords", "keywords": ["退款"], "reply": "x"}])
    text, meta = _reply(r, _req("今天天气不错"))
    assert text == "默认回复" and meta["hit"] is False
    # 没配规则 = 完全不介入
    eff, _ = rules.apply_content_rules(_route(None), _req("退款"))
    assert eff["response_body"] == "默认回复"


def test_匹配范围_最后一条用户消息_系统提示词_全部():
    req = _req("你好", system="你是退款客服")
    assert _reply(_route([{"type": "keywords", "keywords": ["退款"], "scope": "last_user", "reply": "A"}]), req)[0] == "默认回复"
    assert _reply(_route([{"type": "keywords", "keywords": ["退款"], "scope": "system", "reply": "A"}]), req)[0] == "A"
    assert _reply(_route([{"type": "keywords", "keywords": ["退款"], "scope": "all", "reply": "A"}]), req)[0] == "A"
    # last_user 只看最后一条用户消息，更早的用户消息不算
    multi = {"messages": [{"role": "user", "content": "退款"}, {"role": "assistant", "content": "好"}, {"role": "user", "content": "谢谢"}]}
    assert _reply(_route([{"type": "keywords", "keywords": ["退款"], "scope": "last_user", "reply": "A"}]), multi)[0] == "默认回复"


def test_正则取值_编号_命名组():
    r = _route([{"type": "regex", "pattern": r"订单\s*(?P<oid>[A-Z]\d+)\s*的(\S+)", "reply": "订单{{oid}}（{{1}}）的{{2}}：已发货；整句={{0}}"}])
    text, meta = _reply(r, _req("我查一下订单 A1024 的物流"))
    assert text == "订单A1024（A1024）的物流：已发货；整句=订单 A1024 的物流"
    assert meta["vars"]["oid"] == "A1024"


def test_按名字找编号_取含关键词那一行里的值():
    system = "用户资料\n张三 编号 1024\n李四 编号 2048\n"
    r = _route([{
        "type": "keywords", "keywords": ["查询"], "scope": "last_user",
        "extracts": [{"var": "id", "keyword": "李四", "scope": "system"}],
        "reply": "李四的编号是{{id}}",
    }])
    text, _ = _reply(r, _req("帮我查询一下", system=system))
    assert text == "李四的编号是2048"
    # 自己写取值正则
    r2 = _route([{
        "type": "keywords", "keywords": ["查询"],
        "extracts": [{"var": "id", "keyword": "张三", "scope": "system", "pattern": r"编号\s*(\d+)"}],
        "reply": "{{id}}",
    }])
    assert _reply(r2, _req("查询", system=system))[0] == "1024"
    # 找不到那一行 → 空串，不报错
    r3 = _route([{"type": "keywords", "keywords": ["查询"], "extracts": [{"var": "id", "keyword": "王五", "scope": "system"}], "reply": "[{{id}}]"}])
    assert _reply(r3, _req("查询", system=system))[0] == "[]"


def test_回复是JSON时引用的值会转义_仍是合法JSON():
    r = _route([{"type": "regex", "pattern": r"(?s)说\s*(.+)", "reply": '{"answer": "{{1}}", "ok": true}'}])
    text, _ = _reply(r, _req('说 他喊了"你好"\n换行'))
    assert json.loads(text)["answer"] == '他喊了"你好"\n换行'


def test_请求带json_schema不会出错_回复合法与否在日志标出():
    schema = {"response_format": {"type": "json_schema", "json_schema": {"name": "x", "schema": {"type": "object"}}}}
    ok = _route([{"type": "keywords", "keywords": ["退款"], "reply": '{"intent": "refund"}'}])
    text, meta = _reply(ok, _req("退款", **schema))
    assert json.loads(text) == {"intent": "refund"} and meta["jsonValid"] is True
    bad = _route([{"type": "keywords", "keywords": ["退款"], "reply": "纯文本"}])
    text, meta = _reply(bad, _req("退款", **schema))
    assert text == "纯文本" and meta["jsonValid"] is False      # 照回，不报错


def test_content是分段数组也能取到文本():
    req = {"messages": [{"role": "user", "content": [{"type": "text", "text": "我要退款"}, {"type": "image_url", "image_url": {"url": "x"}}]}]}
    assert _reply(_route([{"type": "keywords", "keywords": ["退款"], "reply": "A"}]), req)[0] == "A"


def test_停用的规则跳过():
    r = _route([{"type": "keywords", "keywords": ["退款"], "reply": "A", "enabled": False},
                {"type": "keywords", "keywords": ["退款"], "reply": "B"}])
    assert _reply(r, _req("退款"))[0] == "B"


def test_保存时校验():
    with pytest.raises(ValueError, match="正则写得不对"):
        rules.validate_rules([{"type": "regex", "pattern": "(未闭合"}])
    with pytest.raises(ValueError, match="至少填一个关键词"):
        rules.validate_rules([{"type": "keywords", "keywords": []}])
    with pytest.raises(ValueError, match="重复"):
        rules.validate_rules([{"type": "keywords", "keywords": ["a"], "extracts": [
            {"var": "x", "keyword": "k"}, {"var": "x", "keyword": "k"}]}])
    with pytest.raises(ValueError, match="变量名"):
        rules.validate_rules([{"type": "keywords", "keywords": ["a"], "extracts": [{"var": "1x", "keyword": "k"}]}])
    rules.validate_rules([{"type": "regex", "pattern": r"(\d+)"}])   # 合法的不报


# ───── 意图分类 ─────
SYSTEM_INTENTS = """你是意图分类器，只回编号。可选意图：
- refund 退货退款（例：退货、退款、尺码不对、不想要）
- invoice 开具发票（例：发票、抬头、税号）
- chore 做家务（例：洗衣服、扫地、拖地）
请输出 JSON：{"intent_id": "<编号>"}
"""


def _intent_route(**kw):
    return _route([{"type": "intent", "scope": "system", **kw}])


def test_意图分类_按用户那句话里的关键词回编号():
    cases = [
        ("我想退货，尺码不对", "refund"),
        ("帮我开张发票，要抬头和税号", "invoice"),
        ("今天要洗衣服还要扫地", "chore"),
    ]
    for user, want in cases:
        text, meta = _reply(_intent_route(), _req(user, system=SYSTEM_INTENTS))
        assert json.loads(text) == {"intent_id": want}, (user, text)
        assert meta["hit"] and meta["type"] == "intent"


def test_意图分类_一个都没命中回none_格式固定():
    text, meta = _reply(_intent_route(), _req("明天天气怎么样", system=SYSTEM_INTENTS))
    assert json.loads(text) == {"intent_id": "none"} and meta["noIntentMatched"] is True


def test_意图分类_命中词多的赢_一样多取靠前():
    req = _req("尺码不对想退款，顺便问下发票", system=SYSTEM_INTENTS)
    assert json.loads(_reply(_intent_route(), req)[0])["intent_id"] == "refund"   # 退款+尺码不对 2 个 > 发票 1 个
    req2 = _req("退货还要发票", system=SYSTEM_INTENTS)
    assert json.loads(_reply(_intent_route(), req2)[0])["intent_id"] == "refund"  # 各 1 个，靠前的赢


def test_意图分类_自定义回复和没命中回复_带json_schema不报错():
    r = _intent_route(reply='{"intent_id": "{{id}}", "name": "{{name}}"}', fallback='{"intent_id": "other"}')
    schema = {"response_format": {"type": "json_schema", "json_schema": {"name": "x", "schema": {"type": "object"}}}}
    text, meta = _reply(r, _req("我要开发票", system=SYSTEM_INTENTS, **schema))
    assert json.loads(text) == {"intent_id": "invoice", "name": "开具发票"} and meta["jsonValid"] is True
    text, _ = _reply(r, _req("今天天气", system=SYSTEM_INTENTS, **schema))
    assert json.loads(text) == {"intent_id": "other"}


def test_意图分类_请求里没有意图清单就不适用_交给后面的规则():
    r = _route([
        {"type": "intent", "scope": "system"},
        {"type": "keywords", "keywords": ["你好"], "reply": "嗨"},
    ])
    assert _reply(r, _req("你好", system="你是客服"))[0] == "嗨"


def test_意图清单的几种写法():
    got = rules.parse_intents("- 1：退货（例：退款、退货）\n* A2 开票 (例如：发票)\n• x3 洗衣\n不是清单的一行\n- 单独编号")
    assert [g["id"] for g in got] == ["1", "A2", "x3"]
    assert "退款" in got[0]["keywords"] and "发票" in got[1]["keywords"] and "洗衣" in got[2]["keywords"]
