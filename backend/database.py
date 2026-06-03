"""SQLite数据库操作 —— 异步读写"""

import aiosqlite
import asyncio
from datetime import datetime, timedelta
from typing import Optional

DB_PATH = "weather_data.db"


async def init_db():
    """建表"""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                temperature REAL, humidity REAL, pressure REAL,
                wind_speed REAL, wind_dir REAL, wind_force INTEGER,
                noise REAL, pm25 INTEGER, pm10 INTEGER,
                lux INTEGER, rainfall REAL, solar_radiation INTEGER
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS hourly_stats (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                hour TEXT NOT NULL UNIQUE,
                avg_temp REAL, min_temp REAL, max_temp REAL,
                avg_humi REAL, avg_press REAL,
                avg_wind REAL, max_wind REAL,
                avg_pm25 REAL, max_pm25 REAL,
                total_rain REAL, avg_lux REAL,
                sample_count INTEGER
            )
        """)
        await db.execute("""
            CREATE INDEX IF NOT EXISTS idx_readings_ts ON readings(timestamp)
        """)
        await db.commit()


async def insert_reading(data: dict):
    """插入一条读数 —— 兼容 Arduino简键(temp/humi/press)和数据库全名"""
    t = data.get("temperature") if "temperature" in data else data.get("temp")
    h = data.get("humidity") if "humidity" in data else data.get("humi")
    p = data.get("pressure") if "pressure" in data else data.get("press")
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            INSERT INTO readings (timestamp, temperature, humidity, pressure,
                wind_speed, wind_dir, wind_force, noise, pm25, pm10,
                lux, rainfall, solar_radiation)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            data["timestamp"],
            t, h, p,
            data.get("wind_speed"),
            data.get("wind_dir"),
            data.get("wind_force"),
            data.get("noise"),
            data.get("pm25"),
            data.get("pm10"),
            data.get("lux"),
            data.get("rainfall"),
            data.get("solar_radiation", data.get("solar")),
        ))
        await db.commit()


async def create_hourly_stats(hour_label: str):
    """对过去一小时数据生成统计"""
    async with aiosqlite.connect(DB_PATH) as db:
        row = await db.execute_fetchall("""
            SELECT AVG(temperature), MIN(temperature), MAX(temperature),
                   AVG(humidity), AVG(pressure),
                   AVG(wind_speed), MAX(wind_speed),
                   AVG(pm25), MAX(pm25),
                   SUM(rainfall), AVG(lux), COUNT(*)
            FROM readings
            WHERE timestamp >= ? AND timestamp < ?
        """, (hour_label, (datetime.fromisoformat(hour_label) + timedelta(hours=1)).isoformat()))
        if row and row[0][0] is not None:
            r = row[0]
            await db.execute("""
                INSERT OR REPLACE INTO hourly_stats
                (hour, avg_temp, min_temp, max_temp, avg_humi, avg_press,
                 avg_wind, max_wind, avg_pm25, max_pm25, total_rain, avg_lux, sample_count)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (hour_label, r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9], r[10], r[11]))
            await db.commit()


async def query_history(hours: int = 24, interval_min: int = 5) -> list:
    """查询历史数据（降采样）"""
    since = (datetime.now() - timedelta(hours=hours)).isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        # 按interval_min降采样取平均
        cursor = await db.execute("""
            SELECT timestamp,
                   ROUND(AVG(temperature),1) as temperature,
                   ROUND(AVG(humidity),1) as humidity,
                   ROUND(AVG(pressure),1) as pressure,
                   ROUND(AVG(wind_speed),2) as wind_speed,
                   ROUND(AVG(wind_dir),0) as wind_dir,
                   ROUND(AVG(pm25),0) as pm25,
                   ROUND(AVG(pm10),0) as pm10,
                   ROUND(AVG(lux),0) as lux,
                   ROUND(AVG(rainfall),1) as rainfall,
                   ROUND(AVG(noise),1) as noise,
                   ROUND(AVG(solar_radiation),0) as solar_radiation
            FROM readings
            WHERE timestamp >= ?
            GROUP BY ROUND((julianday(timestamp) - julianday(?)) * 1440 / ?)
            ORDER BY timestamp
        """, (since, since, interval_min))
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]


async def get_stats(period: str = "day") -> dict:
    """获取统计摘要"""
    if period == "day":
        since = (datetime.now() - timedelta(hours=24)).isoformat()
    elif period == "week":
        since = (datetime.now() - timedelta(days=7)).isoformat()
    else:
        since = (datetime.now() - timedelta(hours=24)).isoformat()

    async with aiosqlite.connect(DB_PATH) as db:
        row = await db.execute_fetchall("""
            SELECT AVG(temperature), MAX(temperature), MIN(temperature),
                   AVG(humidity), AVG(wind_speed), MAX(wind_speed),
                   AVG(pm25), MAX(pm25), SUM(rainfall), COUNT(*)
            FROM readings WHERE timestamp >= ?
        """, (since,))
        r = row[0]
        return {
            "period": period,
            "avg_temp": round(r[0], 1) if r[0] else 0,
            "max_temp": round(r[1], 1) if r[1] else 0,
            "min_temp": round(r[2], 1) if r[2] else 0,
            "avg_humidity": round(r[3], 1) if r[3] else 0,
            "avg_wind_speed": round(r[4], 2) if r[4] else 0,
            "max_wind_speed": round(r[5], 2) if r[5] else 0,
            "avg_pm25": round(r[6], 1) if r[6] else 0,
            "max_pm25": round(r[7], 1) if r[7] else 0,
            "total_rainfall": round(r[8], 1) if r[8] else 0,
            "sample_count": r[9] if r[9] else 0
        }


async def cleanup_old_data(days: int = 7):
    """清理旧数据"""
    cutoff = (datetime.now() - timedelta(days=days)).isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM readings WHERE timestamp < ?", (cutoff,))
        await db.commit()
