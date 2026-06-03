"""环境舒适度评估引擎"""

import math
from typing import Optional
from models import ComfortIndices


def _level_4(val: float, thresholds: list) -> str:
    """四段分级"""
    for i, t in enumerate(thresholds):
        if val <= t:
            return ["优", "良", "一般", "较差"][i]
    return "差"


def _level_5(val: float, thresholds: list) -> str:
    """五段分级"""
    for i, t in enumerate(thresholds):
        if val <= t:
            return ["优", "良", "一般", "较差", "差"][i]
    return "差"


# ========== 1. 温湿指数 THI ==========
def calc_thi(temp: float, humidity: float) -> dict:
    """温湿指数 (Temperature-Humidity Index)
    THI = T - 0.55 * (1 - RH/100) * (T - 14.5)
    评估人体对温湿环境的舒适感
    """
    thi = temp - 0.55 * (1 - humidity / 100.0) * (temp - 14.5)

    if thi < 15:
        level, desc = "寒冷", "体感寒冷，注意保暖，减少户外活动。"
    elif thi < 20:
        level, desc = "偏冷", "体感偏凉，建议穿薄外套。"
    elif thi < 25:
        level, desc = "舒适", "体感舒适，宜户外运动。"
    elif thi < 28:
        level, desc = "偏热", "体感偏热，注意补水。"
    else:
        level, desc = "炎热", "体感炎热，注意防暑降温。"

    return {"value": round(thi, 1), "level": level, "description": desc}


# ========== 2. 风冷指数 WCI ==========
def calc_wci(temp: float, wind_speed: float) -> dict:
    """风冷指数 (Wind Chill Index) — 适用于寒冷大风环境
    WCI = 13.12 + 0.6215*T - 11.37*V^0.16 + 0.3965*T*V^0.16
    仅在 T < 10°C 且 V > 1.3 m/s 时有效
    """
    if temp >= 10 or wind_speed <= 1.3:
        return {"value": None, "level": "不适用", "description": "当前温度或风速不满足风冷指数计算条件。"}

    wci = 13.12 + 0.6215 * temp - 11.37 * (wind_speed ** 0.16) + 0.3965 * temp * (wind_speed ** 0.16)

    if wci > -10:
        level, desc = "微冷", "风寒效应轻微，普通冬装即可。"
    elif wci > -25:
        level, desc = "较冷", "风寒效应明显，注意头部手脚保暖。"
    elif wci > -40:
        level, desc = "寒冷", "暴露皮肤有冻伤风险，减少外出。"
    else:
        level, desc = "极寒", "极寒风寒警告！避免长时间户外活动。"

    return {"value": round(wci, 1), "level": level, "description": desc}


# ========== 3. 酷热指数 HI ==========
def calc_hi(temp: float, humidity: float) -> dict:
    """酷热指数 (Heat Index) — 适用于高温高湿环境
    Rothfusz回归公式，仅在 T > 27°C 且 RH > 40% 时有效
    """
    if temp <= 27 or humidity <= 40:
        return {"value": None, "level": "不适用", "description": "当前温度或湿度不满足酷热指数计算条件。"}

    t = temp * 1.8 + 32  # 转华氏度
    rh = humidity

    hi_f = -42.379 + 2.04901523 * t + 10.14333127 * rh \
           - 0.22475541 * t * rh - 6.83783e-3 * t * t \
           - 5.481717e-2 * rh * rh + 1.22874e-3 * t * t * rh \
           + 8.5282e-4 * t * rh * rh - 1.99e-6 * t * t * rh * rh

    hi_c = (hi_f - 32) / 1.8  # 转回摄氏度

    if hi_c < 27:
        level, desc = "舒适", "无明显热不适。"
    elif hi_c < 32:
        level, desc = "注意", "长时间暴露可能疲劳，注意补水。"
    elif hi_c < 41:
        level, desc = "警惕", "热痉挛/热衰竭风险，避免持续户外活动。"
    elif hi_c < 54:
        level, desc = "危险", "中暑风险高！避免户外活动。"
    else:
        level, desc = "极度危险", "中暑 imminent！严禁户外活动。"

    return {"value": round(hi_c, 1), "level": level, "description": desc}


# ========== 4. 不适指数 DI ==========
def calc_di(temp: float, humidity: float) -> dict:
    """不适指数 (Discomfort Index)
    DI = 0.72 * (T + Td) + 40.6, 其中 Td ≈ T - (100-RH)/5
    简化版: DI = 0.72*(T + RH/10) + 40.6
    """
    di = 0.72 * (temp + humidity / 10.0) + 40.6

    if di < 60:
        level, desc = "舒适", "绝大多数人感觉舒适。"
    elif di < 65:
        level, desc = "较舒适", "少数人略感不适。"
    elif di < 70:
        level, desc = "略不适", "约半数人感到不适。"
    elif di < 75:
        level, desc = "不适", "多数人感到不适，易疲劳。"
    elif di < 80:
        level, desc = "很不适", "几乎所有人感到不适，工作效率下降。"
    else:
        level, desc = "危险", "必须采取降温措施！"

    return {"value": round(di, 1), "level": level, "description": desc}


# ========== 5. 空气健康指数 AHI ==========
def calc_ahi(pm25: int, pm10: int) -> dict:
    """空气健康指数 — 基于PM2.5/PM10分段评分

    PM2.5 (μg/m³): 0-35(优) 35-75(良) 75-115(一般) 115-150(较差) 150+(差)
    PM10 (μg/m³):  0-50(优) 50-150(良) 150-250(一般) 250-350(较差) 350+(差)
    """
    def score_pm25(val):
        if val < 0: return 0
        if val <= 35: return val / 35 * 25
        if val <= 75: return 25 + (val - 35) / 40 * 25
        if val <= 115: return 50 + (val - 75) / 40 * 25
        if val <= 150: return 75 + (val - 115) / 35 * 15
        return min(100, 90 + (val - 150) / 100 * 10)

    def score_pm10(val):
        if val < 0: return 0
        if val <= 50: return val / 50 * 25
        if val <= 150: return 25 + (val - 50) / 100 * 25
        if val <= 250: return 50 + (val - 150) / 100 * 25
        if val <= 350: return 75 + (val - 250) / 100 * 15
        return min(100, 90 + (val - 350) / 200 * 10)

    s25 = score_pm25(pm25) if pm25 >= 0 else 0
    s10 = score_pm10(pm10) if pm10 >= 0 else 0
    # PM2.5权重更高
    ahi = s25 * 0.6 + s10 * 0.4

    level = _level_5(ahi, [20, 40, 60, 80])
    desc_map = {
        "优": "空气质量优良，适合开窗通风。",
        "良": "空气质量尚可，可正常户外活动。",
        "一般": "敏感人群应减少户外活动。",
        "较差": "建议佩戴口罩，减少户外停留。",
        "差": "空气污染严重！避免户外活动。"
    }
    return {"value": round(ahi, 1), "level": level, "description": desc_map.get(level, "")}


# ========== 6. 综合舒适度 ==========
def calc_overall(temp: float, humidity: float, wind_speed: float,
                 pm25: int, pm10: int, noise: float) -> ComfortIndices:
    """综合舒适度评分 0-100（越高越舒适）"""

    thi_r = calc_thi(temp, humidity)
    wci_r = calc_wci(temp, wind_speed)
    hi_r  = calc_hi(temp, humidity)
    di_r  = calc_di(temp, humidity)
    ahi_r = calc_ahi(pm25, pm10)

    # --- 温度舒适度 (基于THI) ---
    thi_v = thi_r["value"] or temp
    if 20 <= thi_v <= 26:
        temp_score = 100
    elif 18 <= thi_v <= 28:
        temp_score = 85
    elif 15 <= thi_v <= 30:
        temp_score = 60
    else:
        temp_score = 30

    # --- 湿度舒适度 ---
    if 40 <= humidity <= 60:
        humi_score = 100
    elif 30 <= humidity <= 70:
        humi_score = 85
    elif 20 <= humidity <= 80:
        humi_score = 65
    else:
        humi_score = 40

    # --- 风速舒适度 ---
    if wind_speed < 0.3:
        wind_score = 75
    elif wind_speed <= 5:
        wind_score = 100
    elif wind_speed <= 8:
        wind_score = 70
    else:
        wind_score = 40

    # --- 空气质量 ---
    air_score = max(0, 100 - (ahi_r["value"] or 0))

    # --- 噪声 ---
    if noise < 40:
        noise_score = 100
    elif noise < 55:
        noise_score = 80
    elif noise < 70:
        noise_score = 50
    else:
        noise_score = 20

    # 加权融合
    overall = (temp_score * 0.25 + humi_score * 0.15 + wind_score * 0.10 +
               air_score * 0.35 + noise_score * 0.15)

    overall = round(max(0, min(100, overall)), 1)

    if overall >= 85:
        o_level, advice = "优", "天气条件极佳，非常适合户外活动！"
    elif overall >= 70:
        o_level, advice = "良", "环境总体舒适，可正常安排活动和出行。"
    elif overall >= 50:
        o_level, advice = "一般", "部分指标略差，敏感人群注意防护。"
    elif overall >= 30:
        o_level, advice = "较差", "多个环境指标不佳，建议减少户外停留。"
    else:
        o_level, advice = "差", "环境条件恶劣！建议待在室内，做好防护。"

    return ComfortIndices(
        thi=thi_r["value"], thi_level=thi_r["level"],
        wci=wci_r["value"], wci_level=wci_r["level"],
        hi=hi_r["value"], hi_level=hi_r["level"],
        di=di_r["value"], di_level=di_r["level"],
        ahi=ahi_r["value"], ahi_level=ahi_r["level"],
        overall_score=overall, overall_level=o_level, advice=advice
    )
