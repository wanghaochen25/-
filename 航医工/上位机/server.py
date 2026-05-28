"""
SDP8xx 差压传感器 — 串口 → WebSocket 桥接
启动: python server.py  浏览器: http://localhost:8080
"""

import asyncio, json, os, sys, threading, time

try:
    import serial, serial.tools.list_ports
    from aiohttp import web
except ImportError:
    print("请安装: pip install pyserial aiohttp"); sys.exit(1)

BAUDRATE = 115200
HTTP_PORT = 8080

def find_arduino():
    for p in serial.tools.list_ports.comports():
        desc = (p.description or "") + (p.device or "")
        for kw in ["usbmodem", "ttyACM", "ttyUSB", "arduino", "ch340"]:
            if kw.lower() in desc.lower():
                return p.device
    return None

class Bridge:
    def __init__(self):
        self.ser = None
        self.clients = set()
        self.running = False
        self.loop = None
        self.thread = None

    def open_serial(self):
        port = find_arduino()
        if not port:
            return False
        try:
            self.ser = serial.Serial(port, BAUDRATE, timeout=0.5)
            print(f"[串口] {port}")
            return True
        except Exception as e:
            print(f"[串口] 失败: {e}")
            return False

    def _reader_thread(self):
        """独立线程：阻塞读取串口行，放入 asyncio 队列"""
        # 等待 Arduino 复位完成
        time.sleep(2.5)
        if self.ser and self.ser.is_open:
            self.ser.reset_input_buffer()
        print("[串口] 开始接收")

        while self.running and self.ser and self.ser.is_open:
            try:
                line = self.ser.readline()
                if not line:
                    continue
                text = line.decode("utf-8", "ignore").strip()
                if not text:
                    continue
                # 扔给 asyncio 事件循环处理
                if self.loop:
                    asyncio.run_coroutine_threadsafe(self._handle_line(text), self.loop)
            except serial.SerialException:
                break
            except Exception:
                break

        # 串口断开
        if self.ser:
            try: self.ser.close()
            except: pass
            self.ser = None
        print("[串口] 断开, 3秒后重连...")
        time.sleep(3)
        if self.running and self.open_serial():
            self.thread = threading.Thread(target=self._reader_thread, daemon=True)
            self.thread.start()

    async def _handle_line(self, text):
        try:
            d = json.loads(text)
        except json.JSONDecodeError:
            return
        if "dp" in d:
            await self._broadcast(d)
        elif "error" in d:
            print(f"[Arduino] {d['error']}")
        elif "status" in d:
            print(f"[Arduino] {text}")

    async def _broadcast(self, data):
        msg = json.dumps({"dp": data["dp"], "t": data.get("t", 0)})
        dead = []
        for ws in self.clients:
            try:
                await ws.send_str(msg)
            except:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)

    async def start(self):
        self.running = True
        self.loop = asyncio.get_event_loop()
        if self.open_serial():
            self.thread = threading.Thread(target=self._reader_thread, daemon=True)
            self.thread.start()
        else:
            print("[警告] 串口未就绪")

    async def stop(self):
        self.running = False
        if self.ser:
            try: self.ser.close()
            except: pass

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(ROOT, "data")

async def index(req):
    return web.FileResponse(os.path.join(ROOT, "dashboard.html"))

async def save_handler(req):
    """接收前端记录数据, 保存为 JSON 文件到 data/ 文件夹"""
    try:
        payload = await req.json()
    except Exception:
        return web.json_response({"error": "invalid json"}, status=400)

    os.makedirs(DATA_DIR, exist_ok=True)

    # 文件名: 开始时间
    start = payload.get("startTime", "")
    try:
        from datetime import datetime
        dt = datetime.fromisoformat(start.replace("Z", "+00:00"))
        filename = dt.strftime("%Y%m%d_%H%M%S") + ".json"
    except Exception:
        filename = f"record_{int(time.time())}.json"

    filepath = os.path.join(DATA_DIR, filename)
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print(f"[保存] {filename}  {payload.get('totalPoints',0)} 点")
    return web.json_response({"ok": True, "filename": filename})

async def ws_handler(req):
    ws = web.WebSocketResponse()
    await ws.prepare(req)
    req.app["bridge"].clients.add(ws)
    print(f"[WS] +1 (共{len(req.app['bridge'].clients)})")
    try:
        async for _ in ws:
            pass
    finally:
        req.app["bridge"].clients.discard(ws)
    return ws

async def startup(app):
    app["bridge"] = Bridge()
    asyncio.create_task(app["bridge"].start())

async def shutdown(app):
    await app["bridge"].stop()

def main():
    app = web.Application()
    app.router.add_get("/", index)
    app.router.add_get("/ws", ws_handler)
    app.router.add_post("/save", save_handler)
    app.on_startup.append(startup)
    app.on_shutdown.append(shutdown)
    print(f"\n{'='*50}\n  SDP8xx 数据可视化  http://localhost:{HTTP_PORT}\n{'='*50}\n")
    web.run_app(app, host="0.0.0.0", port=HTTP_PORT, print=lambda *a: None)

if __name__ == "__main__":
    main()