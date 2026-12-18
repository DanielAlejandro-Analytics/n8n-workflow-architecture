"""Prueba de punta a punta de la API de solicitudes (n8n debe estar corriendo y el flujo publicado).

Uso: python tests/probar_api.py
Lee N8N_DEMO_KEY y N8N_DEMO_URL de .env.local. Cada corrida usa un requestId nuevo.
"""
import json, os, sys, time, urllib.request, urllib.error

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
env = dict(l.strip().split("=", 1) for l in open(os.path.join(ROOT, ".env.local"), encoding="utf-8") if "=" in l)
URL, KEY = env["N8N_DEMO_URL"], env["N8N_DEMO_KEY"]


def post(body, key=KEY):
    req = urllib.request.Request(URL, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", **({"X-API-Key": key} if key else {})})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw.decode(errors="replace")


rid = f"prueba-{int(time.time())}"
ok = {"requestId": rid, "name": "Camila Rojas", "email": "camila@ejemplo.cl", "company": "Ferretería Sur",
      "message": "Necesitamos automatizar la conciliación de facturas antes de fin de mes. Presupuesto aprox. 1500 USD."}

cases = [
    ("sin clave -> 403", lambda: post(ok, key=None), 403),
    ("clave errónea -> 403", lambda: post(ok, key="mala"), 403),
    ("contrato inválido -> 400", lambda: post({"requestId": "x", "email": "no-es-correo"}), 400),
    ("solicitud válida -> 201", lambda: post(ok), 201),
    ("misma solicitud otra vez -> 409", lambda: post(ok), 409),
]
fails = 0
for name, call, want in cases:
    code, body = call()
    good = code == want
    if good and want == 400:
        good = {d["field"] for d in body["details"]} >= {"requestId", "name", "email", "message"}
    if good and want == 201:
        c = body["classification"]
        good = body["requestId"] == rid and c["intent"] in {"cotizacion", "soporte", "alianza", "empleo", "otro"} \
            and c["urgency"] in {"alta", "media", "baja"}
    fails += not good
    print(("OK   " if good else "FALLA"), name, "| recibido", code, json.dumps(body, ensure_ascii=False)[:220])
sys.exit(1 if fails else 0)
