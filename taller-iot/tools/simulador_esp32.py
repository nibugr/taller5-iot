"""
Simulador de ESP32: envía un JSON cada 10 s (configurable) a POST /sensor-data.

Uso:
  python simulador_esp32.py                                  # a http://localhost:8000
  python simulador_esp32.py --url https://xxxx.trycloudflare.com
  python simulador_esp32.py --intervalo 2                    # más rápido para probar
  python simulador_esp32.py --caliente                       # fuerza temperatura alta (alerta)
  python simulador_esp32.py --seco                           # fuerza nivel de agua bajo (alerta)
Solo usa la librería estándar de Python (no hay que instalar nada).
"""
import argparse
import json
import random
import time
import urllib.error
import urllib.request

p = argparse.ArgumentParser()
p.add_argument("--url", default="http://localhost:8000")
p.add_argument("--intervalo", type=float, default=10)
p.add_argument("--caliente", action="store_true")
p.add_argument("--seco", action="store_true")
args = p.parse_args()

temp, hum, nivel = 24.0, 55.0, 3
print(f"Enviando a {args.url}/sensor-data cada {args.intervalo}s (Ctrl+C para parar)")

while True:
    temp += random.uniform(-0.6, 0.6)
    hum += random.uniform(-1.5, 1.5)
    if random.random() < 0.1:
        nivel = max(0, min(4, nivel + random.choice([-1, 1])))
    t = 33 + random.uniform(0, 3) if args.caliente else temp
    n = 0 if args.seco else nivel
    body = {
        "deviceId": "esp32_1",
        "temperatura": round(t, 2),
        "humedad": round(max(0, min(100, hum)), 2),
        "nivelAgua": n,
    }
    req = urllib.request.Request(
        args.url.rstrip("/") + "/sensor-data",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            print(r.status, body, r.read().decode())
    except urllib.error.HTTPError as e:
        print("ERROR", e.code, e.read().decode())
    except Exception as e:
        print("ERROR de conexión:", e)
    time.sleep(args.intervalo)
