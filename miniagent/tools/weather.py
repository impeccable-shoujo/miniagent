"""weather：离线 mock 天气查询。"""

from __future__ import annotations

from ..errors import ToolError
from . import ToolContext, ToolRegistry, ToolSpec

DESCRIPTION = "查询指定城市的天气（离线模拟数据）"
PARAMETERS = {
    "type": "object",
    "properties": {
        "city": {"type": "string", "minLength": 1, "maxLength": 20},
    },
    "required": ["city"],
}

_WEATHER = {
    "广州": {"condition": "多云转阵雨", "temp_low": 18, "temp_high": 25, "humidity": 78, "wind": "东南风 2 级", "tip": "出门建议带伞"},
    "厦门": {"condition": "晴", "temp_low": 17, "temp_high": 24, "humidity": 65, "wind": "东北风 3 级", "tip": "适合海边散步"},
    "北京": {"condition": "晴", "temp_low": -3, "temp_high": 6, "humidity": 35, "wind": "北风 3 级", "tip": "注意保暖"},
    "上海": {"condition": "阴", "temp_low": 6, "temp_high": 12, "humidity": 70, "wind": "东风 2 级", "tip": "体感偏凉"},
    "深圳": {"condition": "多云", "temp_low": 19, "temp_high": 26, "humidity": 72, "wind": "东风 2 级", "tip": "紫外线中等"},
    "杭州": {"condition": "小雨", "temp_low": 5, "temp_high": 10, "humidity": 85, "wind": "北风 2 级", "tip": "记得带伞"},
    "成都": {"condition": "阴转小雨", "temp_low": 6, "temp_high": 11, "humidity": 80, "wind": "微风", "tip": "路面湿滑"},
    "武汉": {"condition": "多云", "temp_low": 3, "temp_high": 9, "humidity": 68, "wind": "北风 2 级", "tip": "早晚温差大"},
    "西安": {"condition": "晴间多云", "temp_low": -1, "temp_high": 8, "humidity": 45, "wind": "西北风 2 级", "tip": "空气干燥"},
    "南京": {"condition": "阴", "temp_low": 2, "temp_high": 8, "humidity": 74, "wind": "东北风 2 级", "tip": "注意添衣"},
}


def run(args: dict, ctx: ToolContext) -> dict:
    city = args["city"].strip().removesuffix("市")
    info = _WEATHER.get(city)
    if info is None:
        raise ToolError("未收录该城市天气", hint=f"支持城市: {', '.join(_WEATHER)}")
    return {"city": city, **info}


def register(registry: ToolRegistry) -> None:
    registry.register(ToolSpec("weather", DESCRIPTION, PARAMETERS, run))
