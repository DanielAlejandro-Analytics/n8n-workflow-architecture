"""Revisa que ningún flujo exportado lleve secretos, rutas locales ni datos fijados.

Uso: python herramientas/revisar_json.py   (sale con 1 si encuentra algo; lo corre la CI en cada push)
"""
import glob, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATTERNS = {
    "ruta local de Windows": re.compile(r"\b[A-Za-z]:\\\\[^\\\"]+\\\\"),
    "carpeta de usuario": re.compile(r"/(Users|home)/[A-Za-z]"),
    "clave de Google": re.compile(r"AIza[0-9A-Za-z_-]{30,}"),
    "clave sk-": re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),
    "token de GitHub": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),
    "token de bot de Telegram": re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{35}\b"),
    "Bearer con valor": re.compile(r"Bearer\s+[A-Za-z0-9._-]{20,}"),
}


def problems(text):
    found = [name for name, rx in PATTERNS.items() if rx.search(text)]
    wf = json.loads(text)
    if wf.get("pinData"):
        found.append("pinData con datos reales")
    for node in wf.get("nodes", []):
        for cred in (node.get("credentials") or {}).values():
            if set(cred) - {"id", "name"}:
                found.append(f"credencial con datos en «{node['name']}»")
    return found


# autoprueba: el revisor debe atrapar lo que dice atrapar
assert problems('{"nodes": [], "x": "C:\\\\Users\\\\a"}') == ["ruta local de Windows"]
assert problems('{"nodes": [], "pinData": {"a": [1]}}') == ["pinData con datos reales"]
assert problems('{"nodes": [], "x": "AIza' + "a" * 35 + '"}') == ["clave de Google"]
assert problems('{"nodes": [], "pinData": {}}') == []
assert problems('{"nodes": [], "x": "Mensaje:\\\\n texto"}') == []  # un \\n escapado no es ruta

if __name__ == "__main__":
    bad = 0
    files = sorted(glob.glob(os.path.join(ROOT, "workflows", "**", "*.json"), recursive=True))
    for path in files:
        for p in problems(open(path, encoding="utf-8").read()):
            bad += 1
            print(f"{os.path.relpath(path, ROOT)}: {p}")
    print(f"{len(files)} flujos revisados, {bad} problemas")
    sys.exit(1 if bad else 0)
