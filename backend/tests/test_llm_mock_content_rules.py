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
