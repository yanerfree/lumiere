"""LLM Mock「按内容规则回复」—— 对话类路由看懂请求内容，再按规则生成回答。

和别的应答方式的关系：
  · 智能应答（llm_mock_smart）：行为由请求里写的指令（MODE:/SAY:）决定；开着就整个接管，本模块不介入。
  · 本模块：路由上预先配一串规则，请求内容命中哪条就回哪条；一条都没命中 → 照路由原来的
    「默认 / 随机 / 自定义」回，老路由完全不受影响。

一条规则 = 匹配条件 + 回复内容；按列表顺序匹配，第一条命中的生效。
  scope   看哪一段：last_user（最后一条用户消息）/ system（系统提示词）/ all（全部消息）
  type    keywords（含任一关键词）/ regex（正则）
  reply   回复模板，可以引用请求里的内容：
            {{0}}            整个命中的片段（关键词匹配时是命中的那个关键词）
            {{1}} {{2}}      正则的第 N 个括号
            {{名字}}         正则里的命名括号 (?P<名字>...)，或「取值」里起的变量名
  extracts「按名字找编号」：在某段文本里找「含某关键词的那一行」，取那一行里的某个值，起个变量名给 reply 用。
"""
from __future__ import annotations

import json
import re

MAX_RULES = 50
MAX_EXTRACTS = 10
MAX_SCAN_CHARS = 200_000          # 请求文本太长时只扫前面这么多，免得一条超长请求拖死正则
SCOPES = ("last_user", "system", "all")
TYPES = ("keywords", "regex", "intent")
DEFAULT_INTENT_REPLY = '{"intent_id": "{{id}}"}'
DEFAULT_INTENT_FALLBACK = '{"intent_id": "none"}'
VAR_NAME_RE = re.compile(r"^[A-Za-z_一-鿿][A-Za-z0-9_一-鿿]*$")
_PLACEHOLDER_RE = re.compile(r"\{\{\s*([^{}\s]+)\s*\}\}")
# 「按名字找编号」没写取值规则时的默认取法：关键词后面第一个带数字的词（A1024、10086、ORD-2024-001 都算）
_DEFAULT_VALUE_RE = re.compile(r"[A-Za-z0-9_\-]*\d[A-Za-z0-9_\-]*")


# ───── 取请求里的文本 ─────

def flatten_content(content) -> str:
    """messages[].content 可能是字符串，也可能是 [{type:text,text:...}, ...]。"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for p in content:
            if isinstance(p, str):
                parts.append(p)
            elif isinstance(p, dict) and isinstance(p.get("text"), str):
                parts.append(p["text"])
        return "\n".join(parts)
    return "" if content is None else str(content)


def scope_text(request_body: dict, scope: str) -> str:
    messages = request_body.get("messages") if isinstance(request_body, dict) else None
    if not isinstance(messages, list):
        # 非 chat 形状（Responses 的 input、Gemini 的 contents…）退而求其次：整个请求体当文本
        return json.dumps(request_body, ensure_ascii=False)[:MAX_SCAN_CHARS] if request_body else ""
    msgs = [m for m in messages if isinstance(m, dict)]
    if scope == "last_user":
        for m in reversed(msgs):
            if m.get("role") == "user":
                return flatten_content(m.get("content"))[:MAX_SCAN_CHARS]
        return ""
    if scope == "system":
        return "\n".join(
            flatten_content(m.get("content")) for m in msgs if m.get("role") in ("system", "developer")
        )[:MAX_SCAN_CHARS]
    return "\n".join(flatten_content(m.get("content")) for m in msgs)[:MAX_SCAN_CHARS]


# ───── 匹配 ─────

def compile_pattern(pattern: str) -> re.Pattern:
    return re.compile(pattern, re.IGNORECASE | re.MULTILINE)


def _match(rule: dict, text: str) -> dict | None:
    """命中返回变量表，没命中返回 None。"""
    if not text:
        return None
    if rule.get("type") == "regex":
        try:
            m = compile_pattern(rule.get("pattern") or "").search(text)
        except re.error:
            return None
        if not m:
            return None
        out = {"0": m.group(0)}
        for i, g in enumerate(m.groups(), start=1):
            out[str(i)] = g or ""
        for k, v in m.groupdict().items():
            out[k] = v or ""
        return out
    low = text.lower()
    for kw in rule.get("keywords") or []:
        if kw and kw.lower() in low:
            return {"0": kw}
    return None


def _extract(ex: dict, request_body: dict, default_scope: str) -> str:
    kw = (ex.get("keyword") or "").strip()
    if not kw:
        return ""
    text = scope_text(request_body, ex.get("scope") or default_scope)
    low_kw = kw.lower()
    for line in text.splitlines():
        pos = line.lower().find(low_kw)
        if pos < 0:
            continue
        pattern = (ex.get("pattern") or "").strip()
        if pattern:
            try:
                m = compile_pattern(pattern).search(line)
            except re.error:
                return ""
            if not m:
                return ""
            return (m.group(1) if m.groups() else m.group(0)) or ""
        # 默认：先找关键词后面的，找不到再看整行
        m = _DEFAULT_VALUE_RE.search(line[pos + len(kw):]) or _DEFAULT_VALUE_RE.search(line)
        return m.group(0) if m else ""
    return ""


# ───── 意图分类 ─────
# 场景：网关把「意图清单」写在系统提示词里，让模型从中挑一个编号回来，期望回 {"intent_id": "<编号>"}。
# 清单每行长这样（- 开头，也认 * 和 •）：
#     - <编号> <意图名称>（例：关键词1、关键词2）        编号和名称之间空格 / 冒号 / 顿号都行
# 用户那句话里含某个意图的关键词（名称里的、括号里「例：」后面的）→ 回这一行的编号。
# 关键词匹配到好几个意图时，命中词多的赢，一样多取清单里靠前的。
_INTENT_LINE_RE = re.compile(r"^\s*[-*•]\s*(?P<id>[A-Za-z0-9_.\-]+|[^\s:：、，,（(]+)\s*[:：、，,]?\s*(?P<rest>.*)$")
_KW_SPLIT_RE = re.compile(r"[、，,；;/／|｜\n]+|\s+或\s+|\s+和\s+")
MIN_INTENT_KEYWORD_LEN = 2


def parse_intents(text: str) -> list[dict]:
    """从系统提示词里读出意图清单：[{id, name, keywords}]。读不出来返回空列表。"""
    intents = []
    for line in (text or "").splitlines():
        m = _INTENT_LINE_RE.match(line)
        if not m:
            continue
        rest = (m.group("rest") or "").strip()
        if not rest:
            continue
        pm = re.search(r"[（(](.*)[）)]\s*$", rest)
        desc = pm.group(1) if pm else ""
        name = (rest[:pm.start()] if pm else rest).strip()
        desc = re.sub(r"^\s*(例如|例|比如|如)\s*[:：]?\s*", "", desc)
        kws = []
        for chunk in [name] + _KW_SPLIT_RE.split(desc):
            k = chunk.strip().strip("「」『』\"'“”‘’").strip()
            if len(k) >= MIN_INTENT_KEYWORD_LEN and k.lower() not in [x.lower() for x in kws]:
                kws.append(k)
        intents.append({"id": m.group("id"), "name": name, "keywords": kws})
    return intents


def match_intent(user_text: str, intents: list[dict]) -> tuple[dict, str] | None:
    low = (user_text or "").lower()
    best, best_hits, best_kw = None, 0, ""
    for it in intents:
        hits = [k for k in it["keywords"] if k.lower() in low]
        if len(hits) > best_hits:
            best, best_hits, best_kw = it, len(hits), max(hits, key=len)
    return (best, best_kw) if best else None


# ───── 渲染回复 ─────

def render_reply(template: str, variables: dict) -> str:
    """把 {{变量}} 换成请求里取到的值；取不到的换成空串。
    回复本身是一段 JSON 时，值会先做 JSON 转义，保证换完仍然是合法 JSON
    （否则请求片段里带个引号、换行，整段就废了 —— response_format 要 JSON 的客户端会直接解析失败）。
    """
    try:
        json.loads(template)
        is_json = True
    except (json.JSONDecodeError, TypeError):
        is_json = False

    def sub(m: re.Match) -> str:
        v = str(variables.get(m.group(1), ""))
        return json.dumps(v, ensure_ascii=False)[1:-1] if is_json else v

    return _PLACEHOLDER_RE.sub(sub, template)


def wants_json(request_body: dict) -> bool:
    rf = request_body.get("response_format") if isinstance(request_body, dict) else None
    return isinstance(rf, dict) and rf.get("type") in ("json_object", "json_schema")


# ───── 入口 ─────

def apply_content_rules(route: dict, request_body: dict) -> tuple[dict, dict]:
    """按顺序找第一条命中的规则，把它的回复渲染进路由副本。返回 (生效路由, 日志用的 meta)。
    没命中 → 原路由原样返回，meta 里写明没命中（日志里能看出「规则配了但没生效」）。
    """
    rules = route.get("content_rules") or []
    for idx, rule in enumerate(rules):
        if rule.get("enabled") is False:
            continue
        if rule.get("type") == "intent":
            intents = parse_intents(scope_text(request_body, rule.get("scope") or "system"))
            if not intents:
                continue   # 请求里压根没有意图清单：这条规则不适用，让后面的规则 / 默认回复去处理
            hit = match_intent(scope_text(request_body, "last_user"), intents)
            if hit:
                it, kw = hit
                variables = {"0": kw, "id": it["id"], "name": it["name"]}
                reply = render_reply(rule.get("reply") or DEFAULT_INTENT_REPLY, variables)
            else:
                variables = {"id": "none"}
                reply = render_reply(rule.get("fallback") or DEFAULT_INTENT_FALLBACK, variables)
            eff = dict(route)
            eff["response_mode"] = "default"
            eff["response_body"] = reply
            meta = {"contentRule": {
                "hit": True, "index": idx + 1, "name": rule.get("name") or "", "type": "intent",
                "scope": rule.get("scope") or "system", "intentCount": len(intents), "noIntentMatched": not hit,
                "vars": {k: str(v)[:80] for k, v in variables.items()},
            }}
            if wants_json(request_body):
                try:
                    json.loads(reply)
                    meta["contentRule"]["jsonValid"] = True
                except (json.JSONDecodeError, TypeError):
                    meta["contentRule"]["jsonValid"] = False
            return eff, meta
        variables = _match(rule, scope_text(request_body, rule.get("scope") or "last_user"))
        if variables is None:
            continue
        for ex in rule.get("extracts") or []:
            name = ex.get("var")
            if name:
                variables[name] = _extract(ex, request_body, rule.get("scope") or "last_user")
        reply = render_reply(rule.get("reply") or "", variables)
        eff = dict(route)
        eff["response_mode"] = "default"
        eff["response_body"] = reply
        meta = {"contentRule": {
            "hit": True, "index": idx + 1, "name": rule.get("name") or "",
            "type": rule.get("type"), "scope": rule.get("scope"),
            "vars": {k: str(v)[:80] for k, v in variables.items()},
        }}
        if wants_json(request_body):
            try:
                json.loads(reply)
                meta["contentRule"]["jsonValid"] = True
            except (json.JSONDecodeError, TypeError):
                meta["contentRule"]["jsonValid"] = False   # 客户端要 JSON 但规则回的不是：照回不报错，只在日志里标出来
        return eff, meta
    return route, {"contentRule": {"hit": False, "ruleCount": len(rules)}}


# ───── 保存时的校验（schema 层调用）─────

def validate_rules(rules: list[dict]) -> None:
    """抛 ValueError(中文提示)。运行时对坏规则一律当没命中，这里是把问题拦在保存那一刻。"""
    if len(rules) > MAX_RULES:
        raise ValueError(f"规则最多 {MAX_RULES} 条")
    for i, r in enumerate(rules, start=1):
        tag = f"第 {i} 条规则"
        if r.get("type") == "intent":
            pass   # 意图分类不需要关键词 / 正则：清单在请求的系统提示词里
        elif r.get("type") == "regex":
            p = (r.get("pattern") or "").strip()
            if not p:
                raise ValueError(f"{tag}：正则不能为空")
            try:
                compile_pattern(p)
            except re.error as e:
                raise ValueError(f"{tag}：正则写得不对（{e}）")
        else:
            if not [k for k in (r.get("keywords") or []) if (k or "").strip()]:
                raise ValueError(f"{tag}：至少填一个关键词")
        if len(r.get("extracts") or []) > MAX_EXTRACTS:
            raise ValueError(f"{tag}：「取值」最多 {MAX_EXTRACTS} 个")
        names = set()
        for ex in r.get("extracts") or []:
            v = ex.get("var") or ""
            if not VAR_NAME_RE.match(v):
                raise ValueError(f"{tag}：取值的变量名「{v}」只能用字母、数字、下划线、汉字，且不能以数字开头")
            if v in names:
                raise ValueError(f"{tag}：变量名「{v}」重复了")
            names.add(v)
            if not (ex.get("keyword") or "").strip():
                raise ValueError(f"{tag}：取值「{v}」要填「找含哪个关键词的那一行」")
            if (ex.get("pattern") or "").strip():
                try:
                    compile_pattern(ex["pattern"])
                except re.error as e:
                    raise ValueError(f"{tag}：取值「{v}」的正则写得不对（{e}）")
