"""Fake sensors for 3 cold rooms. Sends a reading for each room every 5 seconds.
Local use:  python sensor_simulator.py
Cloud use:  set COLDCATCH_URL=https://your-app.onrender.com   and   DEVICE_KEY=your-secret
"""
import os
import random
import time
import requests

BASE = os.getenv("COLDCATCH_URL", "http://127.0.0.1:8000").rstrip("/")
URL = BASE + "/api/readings"
DEVICE_KEY = os.getenv("DEVICE_KEY", "fish-sensor-key")   # must match the backend

ROOMS = {
    "Room-1": {"base": 1.5, "cycle": 20, "spike": (15, 16, 17)},
    "Room-2": {"base": 2.3, "cycle": 1,  "spike": ()},
    "Room-3": {"base": 3.0, "cycle": 26, "spike": (9, 10, 11)},
}
temps = {name: cfg["base"] for name, cfg in ROOMS.items()}
step = 0

while True:
    step += 1
    for name, cfg in ROOMS.items():
        spike = (step % cfg["cycle"]) in cfg["spike"]
        target = 8.0 if spike else cfg["base"]
        temps[name] += (target - temps[name]) * 0.5 + random.uniform(-0.2, 0.2)
        humidity = random.uniform(80, 91)
        try:
            r = requests.post(URL, headers={"X-Device-Key": DEVICE_KEY},
                              json={"room": name, "temperature": round(temps[name], 2),
                                    "humidity": round(humidity, 1)}, timeout=15)
            print(f"{name}  {temps[name]:.1f} C  {humidity:.0f} %  ->  {r.status_code}")
        except Exception as e:
            print("Backend not reachable (it may be waking up):", e)
    time.sleep(5)
