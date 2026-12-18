"""Exporta Nocturna desde la base local de n8n en dos versiones para el repo.

- original.json: el flujo que corrió (nov-dic 2026), con rutas locales reemplazadas por configuración.
- rediseno.json: misma lógica, con los fallos delegados al flujo global de errores y grupos de nodos.

Uso: python herramientas/exportar_nocturna.py <ruta a database.sqlite>
"""
import json, os, re, sqlite3, sys, uuid

DB = sys.argv[1]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "workflows", "nocturna")
os.makedirs(OUT, exist_ok=True)
WF_ID = "FRq6WLYO94QgkVwX"
ERR_ID = "OpsErrorGlobal01"
CFG = "Configuración"

row = sqlite3.connect(f"file:{DB}?mode=ro", uri=True).execute(
    "select name, nodes, connections, settings from workflow_entity where id=?", (WF_ID,)).fetchone()
name, nodes, conns, settings = row[0], json.loads(row[1]), json.loads(row[2]), json.loads(row[3])
by = {n["name"]: n for n in nodes}

# La orden original: set PYTHONIOENCODING=utf-8&& "<python.exe>" "<proyecto>\auto\diario.py" <historia> <paso> ...
CMD_RE = re.compile(r'^=set PYTHONIOENCODING=utf-8&& "[^"]+python\.exe" "[^"]+\\auto\\diario\.py" (.*)$', re.S)
NEW_PREFIX = ("=set PYTHONIOENCODING=utf-8&& \"{{ $('" + CFG + "').first().json.python }}\" "
              "\"{{ $('" + CFG + "').first().json.projectDir }}/auto/diario.py\" ")


def sanitize_command(cmd):
    m = CMD_RE.match(cmd)
    assert m, f"orden no reconocida: {cmd[:80]}"
    return NEW_PREFIX + m.group(1)


def add_config(cfg_node):
    a = cfg_node["parameters"]["assignments"]["assignments"]
    a += [{"id": "c3", "name": "python", "value": "python", "type": "string"},
          {"id": "c4", "name": "projectDir", "value": "/ruta/al/proyecto", "type": "string"}]


def check_clean(wf):
    s = json.dumps(wf, ensure_ascii=False)
    assert not re.search(r'\b[A-Za-z]:\\\\[^\\"]+\\\\|python\.exe', s), f"queda una ruta local en {wf['name']}"


def save(fname, wf):
    check_clean(wf)
    with open(os.path.join(OUT, fname), "w", encoding="utf-8") as f:
        json.dump(wf, f, ensure_ascii=False, indent=2)


# ---------- original saneado ----------
orig_nodes = json.loads(json.dumps(nodes))
for n in orig_nodes:
    if n["type"].endswith("executeCommand"):
        n["parameters"]["command"] = sanitize_command(n["parameters"]["command"])
    if n["name"] == CFG:
        add_config(n)
save("original.json", {"name": name + " (original)", "nodes": orig_nodes, "connections": conns,
                       "settings": settings, "pinData": {}, "active": False})

# ---------- rediseño ----------
# Cada paso ahora debe salir con código distinto de 0 si falla (contrato del worker):
# Execute Command lanza el error y lo recoge el flujo global. Por eso sobran los IF por paso.
KEEP_STEPS = [  # (nombre original, nombre nuevo, posición, reintentos de red)
    ("1 · Votos de Instagram", "Contar votos de Instagram", [500, 0], True),
    ("2 · Escribir guion", "Escribir guion del capítulo", [720, 0], False),
    ("3 · Producir video", "Producir escenas", [1080, 0], False),
    ("3b · Elegir audio", "Elegir mejor toma de voz", [1300, 0], False),
    ("3c · Render final", "Renderizar video final", [1520, 0], False),
    ("4 · Revisión de calidad", "Revisar calidad con juez", [1880, 0], False),
    ("5 · Enviar a Telegram", "Enviar vista previa a Telegram", [2100, 0], True),
    ("6 · Esperar tu decisión", "Esperar decisión editorial", [2320, 0], False),
    ("8 · Rehacer con tu indicación", "Rehacer con la indicación", [2540, 260], False),
    ("7 · Publicar en Instagram", "Publicar en Instagram", [2960, 0], True),
]


def nid(n):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "nocturna-" + n))


new_nodes = []
trig = json.loads(json.dumps(by["Cada día 23:00"]))
trig.update(name="Cada día 04:00", position=[0, -100], id=nid("Cada día 04:00"))
trig["parameters"] = {"rule": {"interval": [{"field": "days", "triggerAtHour": 4}]}}
manual = json.loads(json.dumps(by["Probar a mano"]))
manual.update(position=[0, 100], id=nid("Probar a mano"))
cfg = json.loads(json.dumps(by[CFG]))
cfg.update(position=[240, 0], id=nid(CFG))
add_config(cfg)
new_nodes += [trig, manual, cfg]

for old, new, pos, network in KEEP_STEPS:
    n = json.loads(json.dumps(by[old]))
    n["parameters"]["command"] = sanitize_command(n["parameters"]["command"])
    n.pop("onError", None)  # falla => error al flujo global
    n.update(name=new, position=pos, id=nid(new))
    if network:
        n.update(retryOnFail=True, maxTries=2, waitBetweenTries=5000)
    new_nodes.append(n)

# La orden de "rehacer" recibía el motivo del paso anterior en base64; se mantiene igual.
sw = json.loads(json.dumps(by["¿Qué decidiste?"]))
sw.update(name="Enrutar decisión editorial", position=[2540, 0], id=nid("Enrutar decisión editorial"))
sw["parameters"]["options"] = {"fallbackOutput": "extra", "renameFallbackOutput": "Sin respuesta"}
new_nodes.append(sw)
new_nodes.append({"id": nid("Detener: sin decisión editorial"), "name": "Detener: sin decisión editorial",
                  "type": "n8n-nodes-base.stopAndError", "typeVersion": 1, "position": [2760, 260],
                  "parameters": {"errorMessage": "No hubo decisión editorial a tiempo; el capítulo queda sin publicar."}})

# Las expresiones que apuntaban a nodos renombrados
rename = {old: new for old, new, *_ in KEEP_STEPS} | {"¿Qué decidiste?": "Enrutar decisión editorial"}
for n in new_nodes:
    if n["type"].endswith("executeCommand"):
        for old, new in rename.items():
            n["parameters"]["command"] = n["parameters"]["command"].replace(f"$('{old}')", f"$('{new}')")
        assert "$('¿" not in n["parameters"]["command"] and not re.search(r"\$\('\d", n["parameters"]["command"]), n["name"]

c = {}


def link(src, dst, out=0):
    outs = c.setdefault(src, {}).setdefault("main", [])
    while len(outs) <= out:
        outs.append([])
    outs[out].append({"node": dst, "type": "main", "index": 0})


link("Cada día 04:00", CFG)
link("Probar a mano", CFG)
chain = [CFG] + [new for _, new, *_ in KEEP_STEPS[:8]] + ["Enrutar decisión editorial"]
for a, b in zip(chain, chain[1:]):
    link(a, b)
link("Enrutar decisión editorial", "Publicar en Instagram", 0)
link("Enrutar decisión editorial", "Rehacer con la indicación", 1)
link("Enrutar decisión editorial", "Detener: sin decisión editorial", 2)
link("Rehacer con la indicación", "Revisar calidad con juez")


def group(gname, desc, *names):
    assert len(desc) <= 145, gname
    return {"id": str(uuid.uuid5(uuid.NAMESPACE_URL, "g-nocturna-" + gname)), "name": gname,
            "description": desc, "nodeIds": [nid(n) for n in names]}


groups = [
    group("Preparar capítulo", "Cuenta los votos del capítulo anterior y escribe el guion según el giro ganador.",
          "Contar votos de Instagram", "Escribir guion del capítulo"),
    group("Producir video en GPU", "Escenas, mejor toma de voz y render final. Corre en el worker Python local; cada paso se puede reanudar.",
          "Producir escenas", "Elegir mejor toma de voz", "Renderizar video final"),
    group("Aprobar y publicar", "Un juez revisa; una persona aprueba, pide cambios (vuelve al juez) o no responde. Solo lo aprobado se publica.",
          "Revisar calidad con juez", "Enviar vista previa a Telegram", "Esperar decisión editorial",
          "Enrutar decisión editorial", "Rehacer con la indicación", "Detener: sin decisión editorial",
          "Publicar en Instagram"),
]

redesign = {
    "name": "Nocturna · capítulo diario (rediseño)",
    "description": "Orquesta un capítulo diario de una serie de terror votada por el público: votos, guion, video, "
                   "revisión, aprobación humana y publicación. Los fallos van al flujo global de errores.",
    "nodes": new_nodes, "connections": c,
    "settings": {"executionOrder": "v1", "timezone": "America/Santiago", "errorWorkflow": ERR_ID},
    "pinData": {}, "active": False, "nodeGroups": groups,
}
save("rediseno.json", redesign)
print("original:", len(nodes), "nodos · rediseño:", len(new_nodes), "nodos")
