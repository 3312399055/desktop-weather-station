"""串口读取线程 —— 后台监听Arduino JSON数据流"""

import asyncio
import json
import serial
import serial.tools.list_ports
import logging
from datetime import datetime

logger = logging.getLogger(__name__)


class SerialReader:
    """后台串口读取器"""

    def __init__(self, queue: asyncio.Queue, baudrate: int = 115200):
        self.queue = queue
        self.baudrate = baudrate
        self.ser: serial.Serial | None = None
        self._running = False
        self.port_name: str = ""

    def list_ports(self) -> list[str]:
        """列出所有可用串口"""
        ports = serial.tools.list_ports.comports()
        result = []
        for p in ports:
            info = f"{p.device} - {p.description}"
            if p.manufacturer:
                info += f" ({p.manufacturer})"
            result.append(info)
        return result

    def find_arduino_port(self) -> str | None:
        """自动查找Arduino Mega 2560的COM口"""
        ports = serial.tools.list_ports.comports()
        logger.info(f"扫描到 {len(ports)} 个串口:")
        for p in ports:
            logger.info(f"  {p.device}: {p.description} | mfg={p.manufacturer} | hwid={p.hwid}")
        for p in ports:
            desc = f"{p.description} {p.manufacturer or ''} {p.hwid or ''}".lower()
            if any(k in desc for k in ("arduino", "mega", "2560", "ch340", "ftdi", "usb serial", "usb-serial")):
                logger.info(f"自动匹配到: {p.device}")
                return p.device
        if ports:
            logger.info(f"未精确匹配，回退到第一个串口: {ports[0].device}")
            return ports[0].device
        logger.warning("未发现任何串口设备！")
        return None

    def set_port(self, port: str):
        """手动指定串口（跳过自动检测）"""
        self.port_name = port

    async def _try_connect(self) -> bool:
        """尝试打开串口"""
        try:
            self.ser = serial.Serial(self.port_name, self.baudrate, timeout=1)
            logger.info(f"串口已连接: {self.port_name} @ {self.baudrate}")
            return True
        except Exception as e:
            logger.error(f"串口打开失败 ({self.port_name}): {e}")
            return False

    async def read_loop(self):
        """串口读取主循环（需在_ try_connect成功后调用）"""
        loop = asyncio.get_event_loop()
        while self._running:
            try:
                line = await loop.run_in_executor(None, self._read_line)
                if line:
                    data = json.loads(line)
                    data["timestamp"] = datetime.now().isoformat()
                    await self.queue.put(data)
            except json.JSONDecodeError:
                continue  # 忽略非JSON行（如系统启动信息）
            except Exception as e:
                logger.error(f"串口读取错误: {e}")
                await asyncio.sleep(1)

    def _read_line(self) -> str | None:
        """线程安全的行读取"""
        if self.ser and self.ser.is_open:
            try:
                line = self.ser.readline().decode("utf-8", errors="replace").strip()
                return line if line else None
            except serial.SerialException:
                return None
        return None

    async def send_command(self, cmd: dict):
        """向Arduino发送指令"""
        if self.ser and self.ser.is_open:
            data = json.dumps(cmd) + "\n"
            self.ser.write(data.encode("utf-8"))
            logger.info(f"指令已发送: {cmd}")

    async def stop(self):
        """停止串口"""
        self._running = False
        if self.ser and self.ser.is_open:
            self.ser.close()
            logger.info("串口已关闭")
