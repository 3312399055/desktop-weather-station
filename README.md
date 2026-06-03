# 桌面气象站 · 智能监测系统

基于 Arduino + Python + ECharts 的多维气象监测与环境舒适度评估系统。

## 系统架构

```
Arduino Mega 2560 + MAX485 + 超声波气象站
        │ USB串口 (115200 baud)
        ▼
Python FastAPI 后端 (WebSocket + REST API)
        │
        ▼
浏览器前端 (ECharts 可视化)
```

## 功能特性

- **实时数据采集**: 温度、湿度、气压、风速风向、噪声、PM2.5/PM10、光照、雨量等 12 项指标
- **卡尔曼滤波**: 对温度、湿度、气压进行降噪处理
- **Web 可视化**: 仪表盘、风向罗盘、折线图、柱状图、雷达图等
- **环境评估**: 温湿指数(THI)、风冷指数(WCI)、酷热指数(HI)、不适指数(DI)、空气健康指数(AHI) + 综合舒适度评分
- **历史查询**: 支持 1~168 小时历史数据回看
- **模拟模式**: 无需硬件即可运行，内置成都气象特征模拟器

## 快速开始

### 1. 安装依赖

```bash
cd backend
pip install -r requirements.txt
```

### 2. 启动服务

```bash
# 模拟模式（无需硬件）
python main.py --sim

# 串口模式（自动检测 Arduino）
python main.py

# 手动指定串口
python main.py --port COM3
```

### 3. 打开浏览器

访问 http://localhost:8000

## 硬件需求

| 组件 | 型号 |
|------|------|
| 主控板 | Arduino Mega 2560 |
| 通信模块 | MAX485 (RS485) |
| 气象站 | 普锐森社超声波一体式气象站 |

## 技术栈

- **嵌入式**: Arduino (C++) + ModbusMaster 库
- **后端**: Python 3.11 + FastAPI + aiosqlite + pyserial
- **前端**: HTML/CSS/JS + ECharts 5.x
- **通信**: Modbus-RTU (RS485) + WebSocket

## 项目结构

```
├── arduino/
│   └── weather_station/
│       └── weather_station.ino   # Arduino 固件
├── backend/
│   ├── main.py                   # FastAPI 入口
│   ├── serial_reader.py          # 串口读取
│   ├── database.py               # SQLite 操作
│   ├── assessment.py             # 环境评估算法
│   ├── models.py                 # Pydantic 数据模型
│   └── requirements.txt          # Python 依赖
├── frontend/
│   ├── index.html                # Web 界面
│   └── echarts.min.js            # ECharts 库
└── MAX485.PDF                    # MAX485 模块手册
```
