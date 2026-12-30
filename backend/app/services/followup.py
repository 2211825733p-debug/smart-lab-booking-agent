"""多轮只读追问的查询规则。只从用户发言判断意图，历史回答不充当本轮证据。"""
import json
import re
from datetime import date, timedelta

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.common.exceptions import BusinessException


DOCS = "search_lab_docs"
SLOTS = "get_availability"
_RULE = re.compile(
    r"规章|规定|规则|安全规范|开放时间|取消条件|注意事项|防护|穿戴|饮食|奶茶|饮料|零食|"
    r"食物|吸烟|拆修|自行维修|自己.{0,4}(?:拆|修)|(?:设备|仪器).{0,6}(?:坏|故障|异常)|"
    r"(?:允许|可以|能不能|能否).{0,4}(?:带|吃|喝)|(?:周末|周[六日天]).{0,10}开放"
)
_SLOT = re.compile(r"空档|空闲|有空|余量|剩余.{0,4}(?:时段|名额)|还有几台|可用时段|可约时段|能约吗|能预约吗|可以预约吗")
_READ_ONLY = re.compile(r"只(?:想)?查|仅查|先查|先别(?:约|提交)|不要提交|能预约吗|可以预约吗|请问")
_WRITE = re.compile(r"(?:帮我|替我|给我|直接|请|我要|那就).{0,8}(?:预约|订|约一下|取消|提交)|生成.{0,4}确认单")
_TIME_RANGE = re.compile(r"(?:点|时|[:：]\d{2})(?:半|\d{1,2}分?)?(?:到|至|[-—–~～])")
_RELATIVE = re.compile(r"今天|明天|后天|下周|本周|这周|周末|星期|周[一二三四五六日天]")
_CLOCK = re.compile(r"(上午|下午|晚上|中午)?(\d{1,2}|十[一二]?|[一二两三四五六七八九])(?:[:：](\d{2})|点(半)?(?!\d))")
_HOURS = {s: n for n, s in enumerate("零 一 二 三 四 五 六 七 八 九 十 十一 十二".split())}
_HOURS["两"] = 2
_LAB_TOPIC = re.compile(r"计算机|物理|化学")
_REFERENCE = re.compile(r"^那|这里|那里|里面|进去|入内|该室|这间|同一间")


def contextualize_docs(messages, response):
    """仅向省略场所的追问补充规章库已覆盖的单一场所，不拼接原始历史。"""
    call, = response.tool_calls
    query = call["args"].get("query")
    if not isinstance(query, str) or not query.strip() or _LAB_TOPIC.search(query):
        return response
    turns = [m.content.strip() for m in messages
             if isinstance(m, HumanMessage) and isinstance(m.content, str)]
    for i, text in enumerate(reversed(turns[-3:])):
        if re.search(r"别的|其他|另一|换个|换一|实验室\s*#?\d|[A-Za-z]\d{3}", text):
            break
        if "实验室" in text:
            topics = _LAB_TOPIC.findall(text)
            if len(topics) == 1 and text.count("实验室") == 1 and topics[0] + "实验室" in text:
                args = {**call["args"], "query": f"{topics[0]}实验室 {query}"}
                return response.model_copy(update={"tool_calls": [{**call, "args": args}]})
            break
        if not _REFERENCE.search(text) or (i and not _RULE.search(text)):
            break
    return response


def required_read(messages):
    """只收紧有明确查询意图的后续问题，保留首次预约、改草案和取消流程。"""
    turns = [re.sub(r"\s+", "", m.content) for m in messages
             if isinstance(m, HumanMessage) and isinstance(m.content, str)]
    if len(turns) < 2:
        return None
    query = turns[-1]
    if not _READ_ONLY.search(query) and _WRITE.search(query):
        return None
    if re.search(r"我的预约|预约记录|审核状态|短信|催审|提醒我", query):
        return None
    if _RULE.search(query):
        return DOCS
    if not re.search(r"实验室|设备|工作站|仪器|预约|时段|空档", "".join(turns[-4:])):
        return None
    if re.search(r"哪[些个间].{0,6}实验室|所有实验室", query):
        return None  # 尚未选定资源，须先列出实验室，不能强填编号
    if _SLOT.search(turns[-2]) and _DATE.fullmatch(query.rstrip("。？！?!")):
        return SLOTS
    if _SLOT.search(query) or (_TIME_RANGE.search(query) and (
            _READ_ONLY.search(query) or _SLOT.search(turns[-2]) or _READ_ONLY.search(turns[-2]))):
        return SLOTS
    return None


_LAB_ID = re.compile(r"实验室[（(]?(?:编号|ID)?[:：#]?(\d+)", re.I)
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}|今天|明天|后天|(?:本|下|这)?(?:周|星期)[一二三四五六日天]|周末")


def _clarify(text):
    return AIMessage(content=text, response_metadata={"slot_clarification": True})


def _slot_plan(messages, results):
    """从近期用户发言取条件。缺项先追问，只有名称时先用开放列表解析编号。"""
    turns = [re.sub(r"\s+", "", m.content) for m in messages if isinstance(m, HumanMessage)]
    lab, day = None, None
    for text in reversed(turns[-4:]):
        if not day:
            dates = _DATE.findall(text)
            if len(dates) > 1:
                return _clarify("请指定一个要查询的日期。")
            day = dates[0] if dates else None
        if not lab and "实验室" in text and not re.search(r"同一?个实验室|这[间个]实验室|该实验室", text):
            lab = text
        if lab and day:
            break
        if not _DATE.search(text) and not re.search(
                r"实验室|预约|设备|时段|空档|改成|换成|有空|几点|只查|点到|:\d{2}", text):
            break
    if not day:
        return _clarify("请告诉我要查哪一天，例如明天或具体年月日。")
    if not lab:
        return _clarify("请告诉我要查询的实验室名称或编号。")
    expected = {}
    if _RELATIVE.search(day):
        if "get_today" not in results:
            return "get_today"
        today = _payload(results["get_today"]).get("date")
        if not today:
            raise BusinessException("未能核实当前日期，请稍后重试", 503)
        if day in ("今天", "明天", "后天"):
            offset = ("今天", "明天", "后天").index(day)
            expected["date"] = (date.fromisoformat(today) + timedelta(days=offset)).isoformat()
    else:
        expected["date"] = day
    ids = _LAB_ID.findall(lab)
    if len(ids) == 1 and lab.count("实验室") == 1:
        expected["lab_id"] = int(ids[0])
    else:
        if "list_open_labs" not in results:
            return "list_open_labs"
        data = _payload(results["list_open_labs"])
        if not isinstance(data.get("labs"), list):
            raise BusinessException("未能查询开放实验室，请稍后再试", 503)
        matches = [row for row in data["labs"] if row.get("name") and row["name"] in lab]
        if len(matches) != 1 or lab.count("实验室") != 1:
            return _clarify("没有匹配到唯一的开放实验室，请提供实验室的准确名称或编号。")
        expected["lab_id"] = matches[0]["id"]
    return expected


def next_read(messages, required):
    """仅认可最后一条用户消息之后真实执行成功的工具，失败时不让模型猜测。"""
    if not required:
        return None
    start = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
    current = messages[start:]
    results = {m.name: m for m in current if isinstance(m, ToolMessage)}
    if required not in results:
        if required == SLOTS:
            plan = _slot_plan(messages, results)
            if not isinstance(plan, dict):
                return plan
        return required
    result = results[required]
    if required == DOCS:
        if result.status != "success" or not isinstance(result.artifact, list) or not result.artifact:
            raise BusinessException("本次未查到可核实的规章资料，请咨询实验室管理员", 422)
    else:
        data = _payload(result)
        if data.get("ok") is not True or not isinstance(data.get("windows"), list):
            raise BusinessException("未能核实最新空档，请检查实验室、设备、日期和时间后再查", 422)
    return None


def _payload(result):
    if result.status == "success":
        try:
            value = json.loads(result.content)
            if isinstance(value, dict):
                return value
        except (ValueError, TypeError):
            pass
    return {}


def _matches_clock(match, value):
    """核对明确写出的时刻。没有上下午限定的十二小时制允许两种解释。"""
    period, hour, minute, half = match.groups()
    h = int(hour) if hour.isdigit() else _HOURS[hour]
    mm = minute or ("30" if half else "00")
    hours = {h}
    if 1 <= h < 12 and period != "上午" and (not minute or period):
        hours.add(h + 12)
        if period in ("下午", "晚上") or (period == "中午" and h < 6):
            hours.discard(h)
    return any(value == f"{n:02d}:{mm}" for n in hours)


def check_call(messages, response, pending):
    """即使模型忽略指定工具，也不把直接回答或并行草案交给用户。"""
    if not pending:
        return
    calls = response.tool_calls
    if len(calls) != 1 or calls[0]["name"] != pending:
        raise BusinessException("本轮查询没有完成，请补充具体问题后重试", 422)
    if pending == SLOTS:
        query = re.sub(r"\s+", "", next(m.content for m in reversed(messages) if isinstance(m, HumanMessage)))
        args = calls[0]["args"]
        start = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
        expected = _slot_plan(messages, {m.name: m for m in messages[start:] if isinstance(m, ToolMessage)})
        if not isinstance(expected, dict) or any(args.get(k) != v for k, v in expected.items()):
            raise BusinessException("查询条件与问题不符，请核对日期和实验室编号", 422)
        devices = re.findall(r"设备(?:编号)?#?(\d+)", query)
        if len(devices) == 1 and str(args.get("equipment_id")) != devices[0]:
            raise BusinessException("请核对设备编号后再查", 422)
        if _TIME_RANGE.search(query):
            times = [args.get("start_time"), args.get("end_time")]
            clocks = list(_CLOCK.finditer(query))
            if not all(times) or (len(clocks) == 2 and not all(
                    _matches_clock(clock, value) for clock, value in zip(clocks, times))):
                raise BusinessException("查询时段与问题不符，请明确起止时间后再查", 422)
