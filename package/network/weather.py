"""天气查询：Open-Meteo 地理编码 + 实时天气，无需 API Key。

旧版本抓的是 Weather.com 的 class 名去解析中国气象局的 JSON 接口，
两边结构对不上，任何城市都只能拿到 406 / AttributeError。
现在改成「先按城市名拿经纬度，再查当前天气」，失败时降级到 wttr.in。
"""

import requests

_WEATHER_CODE_ZH = {
    0: "晴",
    1: "晴间少云",
    2: "多云",
    3: "阴",
    45: "雾",
    48: "霜雾",
    51: "小毛毛雨",
    53: "毛毛雨",
    55: "大毛毛雨",
    61: "小雨",
    63: "中雨",
    65: "大雨",
    66: "冻雨",
    67: "强冻雨",
    71: "小雪",
    73: "中雪",
    75: "大雪",
    77: "雪粒",
    80: "阵雨",
    81: "强阵雨",
    82: "暴雨",
    85: "阵雪",
    86: "强阵雪",
    95: "雷阵雨",
    96: "雷阵雨伴冰雹",
    99: "强雷暴伴冰雹",
}


# wttr.in 的 lang_zh 经常直接回英文，这里补一张常用天气描述对照
_EN_DESC_ZH = {
    "sunny": "晴",
    "clear": "晴",
    "partly cloudy": "多云",
    "cloudy": "阴",
    "overcast": "阴",
    "mist": "薄雾",
    "fog": "雾",
    "haze": "霾",
    "smoky haze": "烟霾",
    "patchy rain possible": "局部有雨",
    "patchy rain nearby": "周边有雨",
    "light rain": "小雨",
    "moderate rain": "中雨",
    "heavy rain": "大雨",
    "light drizzle": "毛毛雨",
    "patchy light drizzle": "零星毛毛雨",
    "light rain shower": "小阵雨",
    "moderate or heavy rain shower": "强阵雨",
    "thundery outbreaks possible": "可能有雷雨",
    "patchy light rain with thunder": "雷阵雨",
    "light snow": "小雪",
    "moderate snow": "中雪",
    "heavy snow": "大雪",
    "blizzard": "暴雪",
    "patchy snow possible": "局部有雪",
    "freezing fog": "冻雾",
}


def _zh_desc(text: str) -> str:
    key = (text or "").strip().lower()
    return _EN_DESC_ZH.get(key, text or "未知")


def _geocode(city):
    resp = requests.get(
        "https://geocoding-api.open-meteo.com/v1/search",
        params={"name": city, "count": 1, "language": "zh", "format": "json"},
        timeout=8,
    )
    resp.raise_for_status()
    results = (resp.json() or {}).get("results") or []
    return results[0] if results else None


def _from_open_meteo(city):
    place = _geocode(city)
    if not place:
        return None

    resp = requests.get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": place["latitude"],
            "longitude": place["longitude"],
            "current": "temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m",
            "timezone": "auto",
        },
        timeout=8,
    )
    resp.raise_for_status()
    current = (resp.json() or {}).get("current") or {}
    if not current:
        return None

    code = current.get("weather_code")
    return {
        "city": place.get("name") or city,
        "temperature": f"{current.get('temperature_2m')}°C",  # 摄氏温度
        "description": _WEATHER_CODE_ZH.get(code, f"天气代码 {code}"),
        "humidity": f"{current.get('relative_humidity_2m')}%",  # 湿度
        "wind": f"{current.get('wind_speed_10m')} km/h",  # 风速
    }


def _from_wttr(city):
    resp = requests.get(
        f"https://wttr.in/{city}",
        params={"format": "j1"},
        timeout=8,
        headers={"Accept": "application/json"},
    )
    resp.raise_for_status()
    current = (resp.json() or {}).get("current_condition") or []
    if not current:
        return None
    cur = current[0]
    raw_desc = (cur.get("weatherDesc") or [{}])[0].get("value") or "未知"
    desc = _zh_desc(raw_desc)
    return {
        "city": city,
        "temperature": f"{cur.get('temp_C')}°C",
        "description": desc,
        "humidity": f"{cur.get('humidity')}%",
        "wind": f"{cur.get('windspeedKmph')} km/h {cur.get('winddir16Point', '')}".strip(),
    }


def get_weather_from_web(city):
    """返回 {city, temperature, description, humidity, wind}；拿不到时返回 None。"""
    for source in (_from_open_meteo, _from_wttr):
        try:
            info = source(city)
            if info:
                return info
        except requests.exceptions.RequestException as e:
            print(f"网络请求错误（{source.__name__}）: {e}")
        except (ValueError, KeyError) as e:  # JSON 结构异常
            print(f"解析天气数据错误（{source.__name__}）: {e}")
    return None
