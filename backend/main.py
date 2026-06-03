"""气象站Web服务 —— FastAPI入口
启动方式:
  python main.py              自动连接串口（无串口则报错）
  python main.py --sim        模拟气象数据（无需硬件）
  python main.py --port COM3  手动指定串口
  python main.py --sim --port COM3  先尝试串口，失败自动切模拟
"""

import asyncio
import json
import logging
import os
import random
import math
import sys
import time
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Query
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from database import init_db, insert_reading, query_history, get_stats
from assessment import calc_overall
from serial_reader import SerialReader

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s")
logger = logging.getLogger("weather-server")

# ---- 全局状态 ----
SIM_MODE = False
data_queue: asyncio.Queue = asyncio.Queue()
latest_reading: dict = {}
ws_clients: list[WebSocket] = []
serial_reader: SerialReader = SerialReader(data_queue)
data_source_task: asyncio.Task | None = None


async def broadcast(message: dict):
    dead = []
    for ws in ws_clients:
        try:
            await ws.send_json(message)
        except Exception:
            dead.append(ws)
    for ws in dead:
        ws_clients.remove(ws)


async def sim_generator():
    """成都气象数据模拟器 —— 基于成都5月气候特征"""
    logger.info("模拟数据模式已启动（成都气象），每3秒生成一条数据")

    start_real = time.time()
    while True:
        # 真实每6秒=虚拟1小时，4分钟走完一整天
        real_seconds = time.time() - start_real
        virtual_hour = (real_seconds / 6) % 24
        phase = virtual_hour / 24 * 2 * math.pi  # 0=午夜, π/2=6点, π=正午, 3π/2=18点

        # --- 温度：成都5月 18~30℃，平均24℃，凌晨5点最低，下午14点最高 ---
        temp_base = 24 + 6 * math.sin(phase - math.pi / 2)
        temp = temp_base + random.gauss(0, 0.3)

        # --- 湿度：成都典型高湿，65~90%，与温度反相关 ---
        humi_base = 78 - 12 * math.sin(phase - math.pi / 2)
        humi = humi_base + random.gauss(0, 1.5)
        humi = max(55, min(95, humi))

        # --- 大气压：成都海拔~500m，气压约95.5kPa，微幅波动 ---
        pressure = 95.5 + 0.3 * math.sin(phase - math.pi / 3) + random.gauss(0, 0.05)

        # --- 风速：成都盆地风小，0.3~3 m/s ---
        wind_base = 1.2 + 0.8 * math.sin(phase - math.pi / 2)
        wind_speed = max(0.1, wind_base + random.gauss(0, 0.3))
        wind_force = min(6, max(1, round(wind_speed / 1.5)))

        # --- 风向：成都多北风/静风，缓慢偏移 ---
        wind_dir = (350 + 40 * math.sin(phase * 0.25 + random.gauss(0, 0.15))) % 360

        # --- 噪声：成都市区白天55~65dB，夜间45~55dB ---
        noise_base = 55 + 8 * math.sin(phase - math.pi / 2)
        noise = max(42, noise_base + random.gauss(0, 1.5))

        # --- PM2.5/PM10：成都5月中等，早晚高峰偏高 ---
        rush_hour = abs(math.sin(phase * 2))
        pm25_base = 50 + 25 * rush_hour + random.gauss(0, 3)
        pm25 = max(20, min(120, int(pm25_base)))
        pm10 = max(30, min(160, int(pm25 * 1.6 + random.gauss(0, 5))))

        # --- 光照：成都多云，日照偏弱 ---
        sun_altitude = math.sin(phase)
        cloud_factor = random.uniform(0.4, 0.9)  # 多云天气
        if sun_altitude > 0:
            lux = int(60000 * sun_altitude * cloud_factor + random.gauss(0, 1500))
            solar = int(500 * sun_altitude * cloud_factor + random.gauss(0, 15))
        else:
            lux = max(0, int(random.gauss(0, 3)))
            solar = 0

        # --- 雨量：成都5月多雨，~10%概率 ---
        rainfall = 0.0
        if random.random() < 0.06:
            rainfall = round(random.uniform(0.2, 4.0), 1)
        elif random.random() < 0.04:
            rainfall = round(random.uniform(0.1, 0.8), 1)

        data = {
            "timestamp": datetime.now().isoformat(),
            "temp": round(temp, 1),
            "humi": round(humi, 1),
            "press": round(pressure, 1),
            "wind_speed": round(wind_speed, 2),
            "wind_dir": round(wind_dir),
            "wind_force": max(0, wind_force),
            "noise": round(noise, 1),
            "pm25": pm25,
            "pm10": pm10,
            "lux": max(0, lux),
            "rainfall": rainfall,
            "solar_radiation": max(0, solar),
        }
        await data_queue.put(data)
        await asyncio.sleep(3)


async def data_processor():
    """消费数据队列 → 存库 + 广播"""
    while True:
        data = await data_queue.get()
        latest_reading.clear()
        latest_reading.update(data)

        try:
            await insert_reading(data)
        except Exception as e:
            logger.error(f"数据库写入失败: {e}")

        try:
            comfort = calc_overall(
                temp=data.get("temp", 25),
                humidity=data.get("humi", 50),
                wind_speed=data.get("wind_speed", 0),
                pm25=data.get("pm25", 0),
                pm10=data.get("pm10", 0),
                noise=data.get("noise", 45),
            )
            payload = {"reading": data, "comfort": comfort.model_dump()}
        except Exception as e:
            logger.error(f"评估计算失败: {e}")
            payload = {"reading": data, "comfort": None}

        await broadcast(payload)


async def start_mode(mode: str):
    """切换数据源模式: 'sim' 或 'serial'"""
    global SIM_MODE, data_source_task

    # 停止旧数据源
    if data_source_task and not data_source_task.done():
        data_source_task.cancel()
        try:
            await data_source_task
        except asyncio.CancelledError:
            pass

    # 如果切到串口模式，先停模拟
    if mode == "serial":
        await serial_reader.stop()
        serial_reader.port_name = ""
        serial_reader.list_ports()
        port = serial_reader.find_arduino_port()
        if port and await serial_reader._try_connect():
            serial_reader._running = True
            SIM_MODE = False
            data_source_task = asyncio.create_task(serial_reader.read_loop())
            logger.info(f">>> 已切换到串口采集模式 ({port}) <<<")
            return True
        else:
            logger.warning("串口连接失败，保持当前模式")
            return False

    # 切换到模拟模式
    SIM_MODE = True
    data_source_task = asyncio.create_task(sim_generator())
    logger.info(">>> 已切换到模拟数据模式 <<<")
    return True


@asynccontextmanager
async def lifespan(app: FastAPI):
    global data_source_task
    await init_db()
    logger.info("数据库初始化完成")

    proc_task = asyncio.create_task(data_processor())

    if SIM_MODE:
        logger.info(">>> 启动: 模拟数据模式 <<<")
        data_source_task = asyncio.create_task(sim_generator())
    else:
        logger.info(">>> 启动: 串口采集模式 (失败自动切模拟) <<<")
        data_source_task = asyncio.create_task(start_mode("serial"))

    yield
    proc_task.cancel()
    if data_source_task and not data_source_task.done():
        data_source_task.cancel()
    await serial_reader.stop()
    logger.info("服务已停止")


app = FastAPI(title="桌面气象站监控系统", version="2.0", lifespan=lifespan)

# 静态文件（ECharts等）
app.mount("/static", StaticFiles(directory="../frontend"), name="static")


# ---------- WebSocket ----------
@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    ws_clients.append(ws)
    logger.info(f"WebSocket连接: {ws.client.host}, 在线: {len(ws_clients)}")

    if latest_reading:
        try:
            comfort = calc_overall(
                temp=latest_reading.get("temp", 25),
                humidity=latest_reading.get("humi", 50),
                wind_speed=latest_reading.get("wind_speed", 0),
                pm25=latest_reading.get("pm25", 0),
                pm10=latest_reading.get("pm10", 0),
                noise=latest_reading.get("noise", 45),
            )
            await ws.send_json({"reading": latest_reading, "comfort": comfort.model_dump()})
        except Exception as e:
            logger.error(f"WS推送失败: {e}")

    try:
        while True:
            data = await ws.receive_text()
            if data.startswith("{"):
                try:
                    cmd = json.loads(data)
                    await serial_reader.send_command(cmd)
                except json.JSONDecodeError:
                    pass
    except WebSocketDisconnect:
        ws_clients.remove(ws)
        logger.info(f"WebSocket断开, 在线: {len(ws_clients)}")


# ---------- REST API ----------
@app.get("/api/current")
async def api_current():
    if not latest_reading:
        return JSONResponse({"error": "暂无数据，请等待数据生成"}, status_code=503)
    comfort = calc_overall(
        temp=latest_reading.get("temp", 25),
        humidity=latest_reading.get("humi", 50),
        wind_speed=latest_reading.get("wind_speed", 0),
        pm25=latest_reading.get("pm25", 0),
        pm10=latest_reading.get("pm10", 0),
        noise=latest_reading.get("noise", 45),
    )
    return {"reading": latest_reading, "comfort": comfort.model_dump()}


@app.get("/api/history")
async def api_history(
    hours: int = Query(default=24, ge=1, le=168),
    interval: int = Query(default=5, ge=1, le=60),
):
    rows = await query_history(hours, interval)
    return {"data": rows, "count": len(rows)}


@app.get("/api/stats")
async def api_stats(period: str = Query(default="day", pattern="^(day|week|month)$")):
    return await get_stats(period)


@app.get("/api/health")
async def api_health():
    return {
        "status": "running",
        "mode": "simulation" if SIM_MODE else "serial",
        "serial_connected": serial_reader.ser is not None and serial_reader.ser.is_open,
        "serial_port": serial_reader.port_name or "N/A",
        "latest_data": bool(latest_reading),
        "ws_clients": len(ws_clients),
    }


@app.post("/api/mode")
async def api_switch_mode(req: dict):
    """手动切换模式: {"mode": "sim"} 或 {"mode": "serial"}"""
    target = req.get("mode", "")
    if target not in ("sim", "serial"):
        return JSONResponse({"error": "mode must be 'sim' or 'serial'"}, status_code=400)
    success = await start_mode(target)
    return {
        "mode": "simulation" if SIM_MODE else "serial",
        "success": success,
        "serial_port": serial_reader.port_name or "N/A"
    }


@app.get("/favicon.ico")
async def favicon():
    return Response(status_code=204)

@app.get("/")
async def index():
    return FileResponse("../frontend/index.html", headers={
        "Cache-Control": "no-cache, no-store, must-revalidate",
        "Pragma": "no-cache",
        "Expires": "0"
    })


# ---------- 启动入口 ----------
if __name__ == "__main__":
    import uvicorn

    port = 8000
    for arg in sys.argv[1:]:
        if arg == "--sim":
            SIM_MODE = True
        elif arg.startswith("--port="):
            serial_reader.set_port(arg.split("=", 1)[1])
        elif arg == "--port" and len(sys.argv) > sys.argv.index(arg) + 1:
            pass  # 在uvicorn.run之前处理

    print(f"""
  ==============================================
    Weather Station Web Monitor v2.0
    Mode: {"SIMULATION" if SIM_MODE else "AUTO (serial -> sim fallback)"}
    URL:  http://localhost:{port}
  ==============================================
    """)
    uvicorn.run("main:app", host="127.0.0.1", port=port, reload=False)
