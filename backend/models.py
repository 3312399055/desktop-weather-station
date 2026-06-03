"""Pydantic数据模型"""

from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime


class WeatherReading(BaseModel):
    """一次气象站读数"""
    timestamp: datetime
    temperature: float = Field(ge=-50, le=80, description="温度 ℃")
    humidity: float = Field(ge=0, le=100, description="湿度 %RH")
    pressure: float = Field(ge=50, le=110, description="大气压 kPa")
    wind_speed: float = Field(ge=0, description="风速 m/s")
    wind_dir: float = Field(ge=0, le=360, description="风向 °")
    wind_force: int = Field(ge=0, le=12, description="风力等级")
    noise: float = Field(ge=0, description="噪声 dB")
    pm25: int = Field(ge=0, description="PM2.5 μg/m³")
    pm10: int = Field(ge=0, description="PM10 μg/m³")
    lux: int = Field(ge=0, description="光照 Lux")
    rainfall: float = Field(ge=0, description="雨量 mm")
    solar_radiation: int = Field(ge=0, description="太阳辐射 W/m²")


class ComfortIndices(BaseModel):
    """环境舒适度评估结果"""
    thi: Optional[float] = None        # 温湿指数
    thi_level: Optional[str] = None
    wci: Optional[float] = None        # 风冷指数
    wci_level: Optional[str] = None
    hi: Optional[float] = None         # 酷热指数
    hi_level: Optional[str] = None
    di: Optional[float] = None         # 不适指数
    di_level: Optional[str] = None
    ahi: Optional[float] = None        # 空气健康指数
    ahi_level: Optional[str] = None
    overall_score: float = 0           # 综合舒适度 0-100
    overall_level: str = "未知"
    advice: str = ""


class CurrentResponse(BaseModel):
    """GET /api/current 响应"""
    reading: WeatherReading
    comfort: ComfortIndices


class HistoryQuery(BaseModel):
    """历史查询参数"""
    hours: int = Field(default=24, ge=1, le=168)
    interval_minutes: int = Field(default=5, ge=1, le=60)


class StatsResponse(BaseModel):
    """统计摘要"""
    period: str
    avg_temp: float
    max_temp: float
    min_temp: float
    avg_humidity: float
    avg_wind_speed: float
    max_wind_speed: float
    avg_pm25: float
    max_pm25: float
    total_rainfall: float
    sample_count: int


class AlertRule(BaseModel):
    """告警阈值"""
    param: str
    min_val: Optional[float] = None
    max_val: Optional[float] = None
    enabled: bool = True
