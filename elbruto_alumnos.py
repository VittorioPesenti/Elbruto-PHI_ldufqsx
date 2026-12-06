#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
El Bruto (es.elbruto.my) - Creador y entrenador de alumnos
===========================================================

Crea alumnos para tu Bruto (como si alguien entrara por tu enlace de reclutamiento)
y los lleva a la arena cada día para que suban de nivel. Tu maestro gana +1 XP por
cada alumno reclutado y +1 XP cada vez que un alumno sube de nivel.

Los combates los resuelve el servidor del juego: el programa solo elige rival entre
los que te ofrece la arena y lanza el combate, igual que al pinchar en la web.

Solo usa Python 3.8+ (sin instalar nada más).

Uso:
  python elbruto_alumnos.py                  -> menú
  python elbruto_alumnos.py crear 50 --hilos 5   -> crea 50 alumnos, 5 a la vez
  python elbruto_alumnos.py entrenar         -> gasta los combates de hoy de todos los alumnos
  python elbruto_alumnos.py estado           -> niveles, XP y combates que quedan
  python elbruto_alumnos.py bucle            -> entrena ahora y vuelve a revisar cada hora (déjalo abierto)
  python elbruto_alumnos.py bucle --nuevos-por-dia 3   -> además crea 3 alumnos nuevos cada día
  python elbruto_alumnos.py importar NOMBRE TOKEN      -> añade un alumno que ya tengas
  python elbruto_alumnos.py navegador        -> código para ver tus alumnos en la web
  python elbruto_alumnos.py subir --nivel 100 --max 1000   -> crea y entrena a la vez hasta ese nivel
  python elbruto_alumnos.py programar        -> (Windows) entrena solo todos los días a las 06:00
  python elbruto_alumnos.py desprogramar     -> quita esa tarea diaria
  python elbruto_alumnos.py repartir --shards 10   -> divide la lista en 10 archivos (para correr en paralelo)
  python elbruto_alumnos.py fusionar         -> junta otra vez los archivos repartidos
Opciones generales: --maestro PHI   --archivo alumnos.json   --hilos 5 (cuántos a la vez, máx. 10)

Para GitHub Actions: cada "worker" usa su propio archivo (p. ej. estado/shard_00.json), así que
no hay que pasar --shards al entrenar/crear; el reparto se hace una sola vez con "repartir".
"""
import os
import sys

# Anaconda en Windows: si se ejecuta sin "activar" (p. ej. desde el Programador de tareas), las DLL de SSL
# están en Library\bin y no se encuentran. Se añaden antes de importar urllib (que carga ssl).
if os.name == "nt":
    _lib = os.path.join(sys.prefix, "Library", "bin")
    if os.path.isdir(_lib):
        os.environ["PATH"] = _lib + os.pathsep + os.environ.get("PATH", "")
        try:
            os.add_dll_directory(_lib)
        except Exception:
            pass

import argparse
import json
import random
import string
import subprocess
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta

BASE = "https://es.elbruto.my"
API = BASE + "/api/"
UA = "Mozilla/5.0 (compatible; ElBrutoAlumnos/1.0)"
CARPETA = os.path.dirname(os.path.abspath(__file__))
ARCHIVO_DEF = os.path.join(CARPETA, "alumnos.json")

PAUSA_CREAR = (4.0, 8.0)     # segundos entre un alumno nuevo y el siguiente
PAUSA_COMBATE = (2.0, 4.0)   # segundos entre combates
PAUSA_ALUMNO = (1.0, 2.0)    # segundos entre alumnos
HILOS_DEF = 5                # cuántos alumnos se crean / entrenan a la vez
HILOS_MAX = 10               # tope, para no saturar el servidor (es un proyecto de fans)

LIMITE = None                # timestamp (time.time()) en el que hay que parar, o None

_print_lock = threading.Lock()
_print_original = print


def print(*args, **kwargs):  # noqa: A001 - print seguro con varios hilos (líneas sin mezclarse)
    kwargs.setdefault("flush", True)
    with _print_lock:
        _print_original(*args, **kwargs)

MSG_HUMANO = ("El sitio está pidiendo ahora la verificación de Cloudflare (\"soy humano\") para crear Brutos.\n"
              "Eso solo lo puede hacer una persona: mientras siga activa, crea los alumnos desde tu enlace\n"
              "en el navegador ({}/crear.html?m={}) y luego añádelos aquí con la opción Importar.")

try:  # acentos bien en la consola de Windows
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


# ----------------------------------------------------------------------------------------------------------------
# Comunicación con el servidor
# ----------------------------------------------------------------------------------------------------------------
class ApiError(Exception):
    def __init__(self, status, msg, human=False):
        super().__init__(msg)
        self.status = status
        self.human = human


def _q(s):
    return urllib.parse.quote(str(s), safe="")


def _req(method, path, body=None, token=None):
    headers = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": UA}
    if token:
        headers["X-Token"] = token
    data = json.dumps(body).encode("utf-8") if body is not None else None
    espera = 3
    for intento in range(5):
        req = urllib.request.Request(API + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                txt = r.read()
                return json.loads(txt) if txt else {}
        except urllib.error.HTTPError as e:
            try:
                j = json.loads(e.read() or b"{}")
            except Exception:
                j = {}
            # 429 = demasiadas peticiones: siempre se puede reintentar. 502/503/504 solo en lecturas
            # (un POST repetido podría crear dos veces o gastar dos combates).
            if intento < 4 and (e.code == 429 or (method == "GET" and e.code in (502, 503, 504))):
                time.sleep(espera)
                espera *= 2
                continue
            raise ApiError(e.code, j.get("error") or "Error HTTP {}".format(e.code), bool(j.get("human")))
        except (urllib.error.URLError, OSError) as e:
            if method == "GET" and intento < 4:
                time.sleep(espera)
                espera *= 2
                continue
            raise ApiError(0, "Sin conexión con el servidor ({})".format(getattr(e, "reason", e)))
    raise ApiError(0, "El servidor no responde")


def api_humano():
    return _req("GET", "human")


def api_bruto(nombre, token=None):
    return _req("GET", "brute/" + _q(nombre), token=token)["brute"]


def api_nombre(nombre):
    return _req("GET", "name/" + _q(nombre))


def api_crear(nombre, look, maestro):
    return _req("POST", "create", {"name": nombre, "look": look, "master": maestro, "clone": None})


def api_arena(nombre):
    return _req("GET", "arena/" + _q(nombre)).get("rows") or []


def api_combate(nombre, token, rival):
    opp = {"name": rival["name"], "level": rival["level"], "look": rival["look"], "real": True}
    return _req("POST", "fight/start", {"name": nombre, "opp": opp}, token)


def api_ver_combate(fight_id):
    return _req("GET", "fight/" + _q(fight_id))


def api_abandonar(fight_id):
    # Lo mismo que hace la web si cierras la pestaña durante un combate: el servidor lo resuelve él.
    return _req("POST", "fight/abandon", {"fightId": fight_id})


# ----------------------------------------------------------------------------------------------------------------
# Aspecto del Bruto: el mismo cálculo que hace el formulario de la web al escribir el nombre
# ----------------------------------------------------------------------------------------------------------------
def _rand(seed):
    s = [abs(seed) + 131]

    def r(n):
        s[0] = s[0] * 16807 % 2147483647
        return (s[0] & 0x3FFFFFFF) % n
    return r


def aspecto_de_nombre(nombre):
    h = 0
    for ch in nombre.lower():
        c = ord(ch)
        h = ((h ^ c) & 16777215) * c
    r = _rand(h)
    r(1073741823)  # el primer sorteo es el id, no se usa
    return ";".join(str(x) for x in [r(2), 0] + [r(100) for _ in range(14)])


def nombre_al_azar(prefijo):
    prefijo = "".join(ch for ch in prefijo if ch.isascii() and (ch.isalnum() or ch == "_"))[:12]
    largo = max(3, min(7, 16 - len(prefijo)))
    return prefijo + "".join(random.choices(string.ascii_lowercase + string.digits, k=largo))


# ----------------------------------------------------------------------------------------------------------------
# Datos guardados (nombre + llave de cada alumno)
# ----------------------------------------------------------------------------------------------------------------
class Datos:
    def __init__(self, ruta):
        self.ruta = ruta
        self.lock = threading.RLock()
        self.d = {"maestro": None, "alumnos": []}
        if os.path.exists(ruta):
            # utf-8-sig tolera el BOM que a veces deja el Bloc de notas de Windows.
            with open(ruta, "r", encoding="utf-8-sig") as f:
                self.d.update(json.load(f))

    def guardar(self):
        tmp = self.ruta + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.d, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.ruta)

    @property
    def maestro(self):
        return self.d.get("maestro")

    @maestro.setter
    def maestro(self, v):
        self.d["maestro"] = v

    @property
    def alumnos(self):
        return self.d["alumnos"]

    def agregar(self, nombre, token):
        with self.lock:
            for a in self.alumnos:
                if a["nombre"].lower() == nombre.lower():
                    a["token"] = token
                    break
            else:
                self.alumnos.append({"nombre": nombre, "token": token, "creado": date.today().isoformat()})
            self.guardar()


def pausa(rango):
    time.sleep(random.uniform(*rango))


def hora():
    return datetime.now().strftime("%H:%M:%S")


def _agotado():
    """True si se cumplió el presupuesto de --max-minutos."""
    return LIMITE is not None and time.time() >= LIMITE


# ----------------------------------------------------------------------------------------------------------------
# Acciones
# ----------------------------------------------------------------------------------------------------------------
def crear_alumnos(datos, cantidad, prefijo=None, hilos=None):
    hilos = HILOS_DEF if hilos is None else hilos
    maestro = datos.maestro
    try:
        m = api_bruto(maestro)
    except ApiError as e:
        print("No encuentro al maestro '{}': {}".format(maestro, e))
        return 0
    maestro = m["name"]
    prefijo = prefijo if prefijo is not None else maestro + "_"
    try:
        h = api_humano()
        if h.get("on") and not h.get("soft") and not h.get("pass"):
            print(MSG_HUMANO.format(BASE, maestro))
            return 0
    except ApiError:
        pass

    hilos = max(1, min(HILOS_MAX, hilos))
    print("Creando {} alumno(s) para {} (nivel {}), {} a la vez...".format(cantidad, maestro, m.get("level"), hilos))
    parar = threading.Event()
    estado = {"hechos": 0, "fallos_seguidos": 0}
    lock = threading.Lock()

    def uno(_):
        if parar.is_set() or _agotado():
            return
        nombre = None
        for _ in range(15):
            prueba = nombre_al_azar(prefijo)
            try:
                c = api_nombre(prueba)
            except ApiError as e:
                print("  No pude comprobar el nombre: {}".format(e))
                parar.set()
                return
            if c.get("valid") and c.get("free"):
                nombre = prueba
                break
            if not c.get("valid"):
                if not parar.is_set():
                    print("  El prefijo '{}' no sirve (solo letras, números y _, máx. 16).".format(prefijo))
                parar.set()
                return
        if not nombre or parar.is_set():
            return
        try:
            r = api_crear(nombre, aspecto_de_nombre(nombre), maestro)
        except ApiError as e:
            with lock:
                estado["fallos_seguidos"] += 1
                demasiados = estado["fallos_seguidos"] >= 5
            if e.human:
                if not parar.is_set():
                    print(MSG_HUMANO.format(BASE, maestro))
                parar.set()
            else:
                print("  [{}] No se pudo crear {}: {}".format(hora(), nombre, e))
                if demasiados and not parar.is_set():
                    print("  Demasiados errores seguidos: me detengo.")
                    parar.set()
            return
        b = r["brute"]
        datos.agregar(b["name"], r["token"])
        with lock:
            estado["hechos"] += 1
            estado["fallos_seguidos"] = 0
            n = estado["hechos"]
        print("  [{}] {}/{}  {} creado (alumno de {})".format(hora(), n, cantidad, b["name"], b.get("master")))
        pausa(PAUSA_CREAR)

    try:
        with ThreadPoolExecutor(hilos) as ex:
            list(ex.map(uno, range(cantidad)))
    except KeyboardInterrupt:
        parar.set()
        raise
    hechos = estado["hechos"]
    try:
        m = api_bruto(maestro)
        print("{} ahora tiene {} alumno(s) y está en nivel {}.".format(maestro, m.get("pupilCount"), m.get("level")))
    except ApiError:
        pass
    return hechos


def ordenar_rivales(filas, nivel):
    # Ganar a un Bruto 3 o más niveles por debajo solo da 1 XP (lo mismo que perder),
    # así que se prefiere el más débil de los que aún dan 2 XP.
    utiles = [r for r in filas if r.get("level", 1) > nivel - 3] or list(filas)
    random.shuffle(utiles)
    utiles.sort(key=lambda r: r.get("level", 1))
    return utiles


def entrenar_alumno(a, detalle=True):
    nombre, token = a["nombre"], a["token"]
    if _agotado():
        return (0, 0, 0)
    try:
        b = api_bruto(nombre, token)
    except ApiError as e:
        print("  {}: no se pudo leer ({})".format(nombre, e))
        return None
    if not b.get("mine"):
        print("  {}: la llave guardada ya no vale (¿le pusieron contraseña?). Se omite.".format(nombre))
        return None
    nivel_ini, ganados, perdidos = b["level"], 0, 0
    if b.get("fightsLeft", 0) <= 0:
        print("  {:<16} sin combates hoy  (nivel {}, {}/{} XP)".format(nombre, b["level"], b.get("xp"), b.get("xpNeeded")))
        return (0, 0, 0)
    while b.get("fightsLeft", 0) > 0:
        if _agotado():
            break
        try:
            filas = api_arena(nombre)
        except ApiError as e:
            print("  {}: no se pudo abrir la arena ({})".format(nombre, e))
            break
        rivales = ordenar_rivales(filas, b["level"])
        if not rivales:
            print("  {}: la arena no ofrece rivales ahora mismo".format(nombre))
            break
        res, error = None, None
        for rival in rivales[:2]:
            try:
                res = api_combate(nombre, token, rival)
                break
            except ApiError as e:
                error = e
                if e.status in (0, 429) or e.status >= 500:
                    break
        if res is None:
            print("  {}: no se pudo combatir ({})".format(nombre, error))
            break
        fid = res.get("fightId")
        try:
            f = api_ver_combate(fid)
            if not f.get("ended"):
                api_abandonar(fid)
                time.sleep(1.5)
                f = api_ver_combate(fid)
        except ApiError:
            f = {}
        rival = (res.get("opponent") or {}).get("name", "?")
        if f.get("won") is True:
            ganados += 1
            txt = "GANA "
        elif f.get("won") is False:
            perdidos += 1
            txt = "pierde"
        else:
            txt = "(pendiente)"
        try:
            b = api_bruto(nombre, token)
        except ApiError:
            b["fightsLeft"] = res.get("fightsLeft", b.get("fightsLeft", 1) - 1)
        subio = "  ¡SUBE A NIVEL {}!".format(b["level"]) if b.get("level", 0) > nivel_ini else ""
        if detalle:
            print("  [{}] {:<16} {} vs {:<16} -> nivel {}, {}/{} XP{}".format(
                hora(), nombre, txt, rival, b.get("level"), b.get("xp"), b.get("xpNeeded"), subio))
        nivel_ini = max(nivel_ini, b.get("level", 0))
        if b.get("fightsLeft", 0) > 0:
            pausa(PAUSA_COMBATE)
    if not detalle:
        print("  [{}] {:<16} entrenado: {}V/{}D -> nivel {}".format(hora(), nombre, ganados, perdidos, b.get("level")))
    return (ganados, perdidos, b.get("level", 0))


def entrenar_todos(datos, hilos=None):
    hilos = max(1, min(HILOS_MAX, HILOS_DEF if hilos is None else hilos))
    alumnos = list(datos.alumnos)
    if not alumnos:
        print("No hay alumnos guardados. Crea algunos primero.")
        return
    print("[{}] Entrenando a {} alumno(s), {} a la vez...".format(hora(), len(alumnos), hilos))
    t0 = time.time()

    def uno(a):
        if _agotado():
            return (0, 0, 0)
        r = entrenar_alumno(a)
        pausa(PAUSA_ALUMNO)
        return r

    with ThreadPoolExecutor(hilos) as ex:
        res = list(ex.map(uno, alumnos))
    tg = sum(r[0] for r in res if r)
    tp = sum(r[1] for r in res if r)
    print("[{}] Listo en {:.0f} min: {} victorias y {} derrotas.".format(hora(), (time.time() - t0) / 60, tg, tp))
    if datos.maestro:
        try:
            m = api_bruto(datos.maestro)
            print("Tu maestro {}: nivel {} ({}/{} XP), {} alumno(s).".format(
                m["name"], m.get("level"), m.get("xp"), m.get("xpNeeded"), m.get("pupilCount")))
        except ApiError:
            pass


def mostrar_estado(datos, solo_maestro=False):
    if datos.maestro:
        try:
            m = api_bruto(datos.maestro)
            print("Maestro {}: nivel {} ({}/{} XP) - {} alumno(s) - {}V/{}D".format(
                m["name"], m.get("level"), m.get("xp"), m.get("xpNeeded"), m.get("pupilCount"), m.get("wins"), m.get("losses")))
        except ApiError as e:
            print("Maestro {}: no se pudo leer ({})".format(datos.maestro, e))
    if solo_maestro:
        return
    if not datos.alumnos:
        print("Todavía no hay alumnos guardados.")
        return
    print("")
    print("{:<17}{:>6}{:>9}{:>11}{:>14}".format("Alumno", "Nivel", "XP", "V / D", "Combates hoy"))
    print("-" * 57)
    for a in datos.alumnos:
        try:
            b = api_bruto(a["nombre"], a["token"])
            llave = "" if b.get("mine") else "  (llave inválida)"
            print("{:<17}{:>6}{:>9}{:>11}{:>14}{}".format(
                b["name"], b.get("level"), "{}/{}".format(b.get("xp"), b.get("xpNeeded")),
                "{} / {}".format(b.get("wins"), b.get("losses")), b.get("fightsLeft"), llave))
        except ApiError as e:
            print("{:<17} error: {}".format(a["nombre"], e))
        time.sleep(0.3)


def importar(datos, nombre, token):
    try:
        b = api_bruto(nombre, token.strip())
    except ApiError as e:
        print("No se pudo leer {}: {}".format(nombre, e))
        return
    if not b.get("mine"):
        print("Esa llave no corresponde a {}.".format(b["name"]))
        return
    datos.agregar(b["name"], token.strip())
    print("{} añadido (nivel {}, maestro: {}).".format(b["name"], b.get("level"), b.get("master") or "ninguno"))


def repartir(datos, shards, salida, forzar=False):
    """Divide los alumnos en `shards` archivos para que cada worker los use por separado.

    Reparte en round-robin (alumno 0 -> shard 0, alumno 1 -> shard 1, ...), así los niveles
    quedan mezclados y el trabajo pesa más o menos igual en todos los workers.
    """
    shards = max(1, shards)
    archivos = ["{}{:02d}.json".format(salida, i) for i in range(shards)]
    if not forzar and any(os.path.exists(a) for a in archivos):
        print("Ya existen archivos de reparto (por ejemplo {}).".format(archivos[0]))
        print("Si de verdad quieres rehacerlos, usa --forzar (se pierde lo que haya dentro).")
        return
    cubos = [{"maestro": datos.maestro, "alumnos": []} for _ in range(shards)]
    for i, a in enumerate(datos.alumnos):
        cubos[i % shards]["alumnos"].append(a)
    carpeta = os.path.dirname(archivos[0])
    if carpeta:
        os.makedirs(carpeta, exist_ok=True)
    for ruta, cubo in zip(archivos, cubos):
        tmp = ruta + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cubo, f, ensure_ascii=False, indent=2)
        os.replace(tmp, ruta)
        print("  {:<28} {:>5} alumno(s)".format(ruta, len(cubo["alumnos"])))
    print("Listo: {} alumno(s) repartidos en {} archivo(s).".format(len(datos.alumnos), shards))


def fusionar(datos, patron):
    """Junta los archivos repartidos en la lista principal (sin duplicar nombres)."""
    import glob
    archivos = sorted(glob.glob(patron))
    if not archivos:
        print("No encontré archivos con el patrón {}".format(patron))
        return
    vistos = {}
    for ruta in archivos:
        try:
            with open(ruta, "r", encoding="utf-8-sig") as f:
                d = json.load(f)
        except (OSError, ValueError) as e:
            print("  {}: no se pudo leer ({})".format(ruta, e))
            continue
        if not datos.maestro and d.get("maestro"):
            datos.maestro = d["maestro"]
        for a in d.get("alumnos", []):
            nombre = a.get("nombre")
            if nombre:
                vistos[nombre.lower()] = a
    datos.d["alumnos"] = list(vistos.values())
    datos.guardar()
    print("Fusionados {} archivo(s): {} alumno(s) únicos en {}.".format(len(archivos), len(datos.alumnos), datos.ruta))


def codigo_navegador(datos):
    pares = [[a["nombre"], a["token"]] for a in datos.alumnos]
    js = ("(function(){var k='elbruto-classic-v2',d;try{d=JSON.parse(localStorage.getItem(k))}catch(e){}"
          "if(!d||!d.tokens)d={current:null,tokens:{},names:{}};" + json.dumps(pares) +
          ".forEach(function(p){var n=p[0].toLowerCase();d.tokens[n]=p[1];d.names[n]=p[0];});"
          "localStorage.setItem(k,JSON.stringify(d));alert('Alumnos añadidos: '+" + str(len(pares)) + ");})();")
    print("Para ver y manejar tus alumnos también desde la web:")
    print("1) Abre {} en el navegador (en la misma pestaña donde juegas).".format(BASE))
    print("2) Pulsa F12, ve a la pestaña Consola, pega esta línea y pulsa Enter:\n")
    print(js)
    print("\n(Las llaves son como contraseñas: no compartas esta línea.)")


def subir_maestro(datos, nivel_obj, maximo, hilos_crear=2, hilos_entrenar=6, prefijo=None):
    """Tubería: unos hilos crean alumnos y otros los entrenan apenas nacen, hasta que el maestro
    llega a nivel_obj, se crean `maximo` alumnos o el sitio pide la verificación humana."""
    import queue
    maestro = datos.maestro
    try:
        m = api_bruto(maestro)
    except ApiError as e:
        print("No encuentro al maestro '{}': {}".format(maestro, e))
        return
    maestro = m["name"]
    if m.get("level", 0) >= nivel_obj:
        print("{} ya está en nivel {}.".format(maestro, m["level"]))
        return
    prefijo = prefijo if prefijo is not None else maestro + "_"
    try:
        h = api_humano()
        if h.get("on") and not h.get("soft") and not h.get("pass"):
            print(MSG_HUMANO.format(BASE, maestro))
            return
    except ApiError:
        pass
    hilos_crear = max(1, min(HILOS_MAX, hilos_crear))
    hilos_entrenar = max(1, min(HILOS_MAX, hilos_entrenar))
    print("Subiendo a {} de nivel {} a {}: creo {} a la vez y entreno {} a la vez (máx. {} alumnos nuevos).".format(
        maestro, m["level"], nivel_obj, hilos_crear, hilos_entrenar, maximo))

    cola = queue.Queue()
    parar = threading.Event()
    lock = threading.Lock()
    st = {"reservados": 0, "creados": 0, "entrenados": 0, "v": 0, "d": 0, "fallos": 0, "nivel": m["level"]}
    t0 = time.time()

    def creador():
        while not parar.is_set():
            if _agotado():
                parar.set()
                return
            with lock:
                if st["reservados"] >= maximo:
                    return
                st["reservados"] += 1
            nombre = None
            for _ in range(15):
                prueba = nombre_al_azar(prefijo)
                try:
                    c = api_nombre(prueba)
                except ApiError:
                    break
                if c.get("valid") and c.get("free"):
                    nombre = prueba
                    break
            try:
                if not nombre:
                    raise ApiError(0, "no encontré un nombre libre")
                r = api_crear(nombre, aspecto_de_nombre(nombre), maestro)
            except ApiError as e:
                with lock:
                    st["reservados"] -= 1
                    st["fallos"] += 1
                    muchos = st["fallos"] >= 5
                if e.human:
                    if not parar.is_set():
                        print(MSG_HUMANO.format(BASE, maestro))
                    parar.set()
                    return
                print("  [{}] No se pudo crear {}: {}".format(hora(), nombre, e))
                if muchos:
                    print("  Demasiados errores seguidos al crear: me detengo.")
                    parar.set()
                    return
                time.sleep(10)
                continue
            b = r["brute"]
            datos.agregar(b["name"], r["token"])
            with lock:
                st["creados"] += 1
                st["fallos"] = 0
            cola.put({"nombre": b["name"], "token": r["token"]})
            pausa(PAUSA_CREAR)

    def entrenador():
        while True:
            if _agotado():
                parar.set()
            try:
                a = cola.get(timeout=3)
            except queue.Empty:
                if not any(t.is_alive() for t in creadores):
                    return
                continue
            r = entrenar_alumno(a, detalle=False)
            if r:
                with lock:
                    st["entrenados"] += 1
                    st["v"] += r[0]
                    st["d"] += r[1]

    def vigia():
        while any(t.is_alive() for t in creadores + entrenadores):
            if _agotado() and not parar.is_set():
                print("[{}] Tiempo máximo alcanzado: dejo de crear y termino lo que está en cola.".format(hora()))
                parar.set()
            for _ in range(60):
                if not any(t.is_alive() for t in creadores + entrenadores):
                    return
                time.sleep(1)
            try:
                mm = api_bruto(maestro)
            except ApiError:
                continue
            st["nivel"] = mm.get("level", st["nivel"])
            print("[{}] >>> {} nivel {} ({}/{} XP) | creados {} | entrenados {} | en cola {} | {:.0f} min".format(
                hora(), maestro, mm.get("level"), mm.get("xp"), mm.get("xpNeeded"), st["creados"], st["entrenados"],
                cola.qsize(), (time.time() - t0) / 60))
            if mm.get("level", 0) >= nivel_obj and not parar.is_set():
                print("¡{} llegó a nivel {}! Dejo de crear (termino de entrenar los que faltan).".format(maestro, mm["level"]))
                parar.set()

    creadores = [threading.Thread(target=creador, daemon=True) for _ in range(hilos_crear)]
    entrenadores = [threading.Thread(target=entrenador, daemon=True) for _ in range(hilos_entrenar)]
    for t in creadores + entrenadores:
        t.start()
    v = threading.Thread(target=vigia, daemon=True)
    v.start()
    try:
        for t in creadores + entrenadores:
            while t.is_alive():
                t.join(1)
    except KeyboardInterrupt:
        parar.set()
        print("\nDetenido. Los alumnos creados hasta ahora quedaron guardados.")
        raise
    try:
        mm = api_bruto(maestro)
        print("[{}] Fin: {} alumnos creados y {} entrenados ({}V/{}D) en {:.0f} min. {} está en nivel {} ({}/{} XP) con {} alumnos.".format(
            hora(), st["creados"], st["entrenados"], st["v"], st["d"], (time.time() - t0) / 60,
            maestro, mm.get("level"), mm.get("xp"), mm.get("xpNeeded"), mm.get("pupilCount")))
    except ApiError:
        pass


TAREA = "ElBruto alumnos"


def programar_diario(hora_txt="06:00"):
    if os.name != "nt":
        print("Esta opción es para Windows. En otros sistemas usa cron con: python elbruto_alumnos.py entrenar --registro")
        return
    exe = sys.executable
    sin_ventana = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.exists(sin_ventana):
        exe = sin_ventana
    tr = '"{}" "{}" entrenar --registro'.format(exe, os.path.abspath(__file__))
    r = subprocess.run(["schtasks", "/create", "/tn", TAREA, "/sc", "daily", "/st", hora_txt, "/tr", tr, "/f"],
                       capture_output=True, text=True)
    if r.returncode == 0:
        print("Listo: tus alumnos se entrenarán solos todos los días a las {} (con el PC encendido).".format(hora_txt))
        print("El resultado queda en: {}".format(os.path.join(CARPETA, "registro.txt")))
        print("No muevas esta carpeta de sitio; si la mueves, vuelve a programarlo.")
    else:
        print("Windows no dejó crear la tarea:\n{}".format((r.stderr or r.stdout).strip()))


def desprogramar():
    if os.name != "nt":
        return
    r = subprocess.run(["schtasks", "/delete", "/tn", TAREA, "/f"], capture_output=True, text=True)
    print("Entrenamiento diario quitado." if r.returncode == 0 else (r.stderr or r.stdout).strip())


def bucle(datos, cada_min, nuevos_por_dia):
    print("Modo automático: entreno ahora y vuelvo a revisar cada {} min. Ctrl+C para salir.".format(cada_min))
    while True:
        if nuevos_por_dia > 0 and datos.d.get("ultimo_dia_creacion") != date.today().isoformat():
            hechos = crear_alumnos(datos, nuevos_por_dia)
            if hechos:
                datos.d["ultimo_dia_creacion"] = date.today().isoformat()
                datos.guardar()
        try:
            entrenar_todos(datos)
        except ApiError as e:
            print("Error: {}".format(e))
        prox = datetime.now() + timedelta(minutes=cada_min)
        print("Próxima revisión a las {}.\n".format(prox.strftime("%H:%M")))
        time.sleep(cada_min * 60)


# ----------------------------------------------------------------------------------------------------------------
# Menú y línea de comandos
# ----------------------------------------------------------------------------------------------------------------
def pedir_int(texto, defecto):
    v = input("{} [{}]: ".format(texto, defecto)).strip()
    try:
        return int(v) if v else defecto
    except ValueError:
        return defecto


def menu(datos):
    while True:
        print("\n=== El Bruto: alumnos de {} ({} guardados) ===".format(datos.maestro, len(datos.alumnos)))
        print("1) Crear alumnos")
        print("2) Entrenar a todos (combates de hoy)")
        print("3) Ver estado")
        print("4) Modo automático (entrena cada día; deja la ventana abierta)")
        print("5) Importar un alumno (nombre + llave)")
        print("6) Ver mis alumnos también en la web")
        print("7) Cambiar maestro")
        print("8) Programar entrenamiento diario en Windows (sin dejar nada abierto)")
        print("9) Quitar el entrenamiento diario")
        print("10) Subir al maestro hasta un nivel (crea y entrena a la vez)")
        print("0) Salir")
        op = input("> ").strip()
        try:
            if op == "1":
                n = pedir_int("¿Cuántos alumnos?", 10)
                pre = input("Prefijo del nombre [{}_]: ".format(datos.maestro)).strip() or None
                h = pedir_int("¿Cuántos a la vez? (1-{})".format(HILOS_MAX), HILOS_DEF)
                crear_alumnos(datos, max(1, n), pre, h)
            elif op == "2":
                h = pedir_int("¿Cuántos a la vez? (1-{})".format(HILOS_MAX), HILOS_DEF)
                entrenar_todos(datos, h)
            elif op == "3":
                mostrar_estado(datos)
            elif op == "4":
                cada = pedir_int("¿Cada cuántos minutos reviso?", 60)
                nuevos = pedir_int("¿Alumnos nuevos a crear cada día? (0 = ninguno)", 0)
                bucle(datos, max(10, cada), max(0, nuevos))
            elif op == "5":
                n = input("Nombre del alumno: ").strip()
                t = input("Llave (token): ").strip()
                if n and t:
                    importar(datos, n, t)
            elif op == "6":
                codigo_navegador(datos)
            elif op == "7":
                n = input("Nombre del maestro: ").strip()
                if n:
                    datos.maestro = n
                    datos.guardar()
            elif op == "8":
                h = input("¿A qué hora? (HH:MM) [06:00]: ").strip() or "06:00"
                programar_diario(h)
            elif op == "9":
                desprogramar()
            elif op == "10":
                nv = pedir_int("¿Hasta qué nivel?", 100)
                mx = pedir_int("¿Máximo de alumnos nuevos?", 1000)
                hc = pedir_int("¿Cuántos crear a la vez?", 2)
                he = pedir_int("¿Cuántos entrenar a la vez?", 6)
                subir_maestro(datos, nv, max(1, mx), hc, he)
            elif op == "0":
                return
        except KeyboardInterrupt:
            print("\n(interrumpido)")


def main():
    global HILOS_DEF, LIMITE
    ap = argparse.ArgumentParser(description="Crea y entrena alumnos para tu Bruto en es.elbruto.my")
    ap.add_argument("--maestro", help="nombre de tu Bruto (por defecto el guardado en alumnos.json)")
    ap.add_argument("--archivo", default=ARCHIVO_DEF, help="dónde se guardan los alumnos y sus llaves")
    ap.add_argument("--hilos", type=int, default=HILOS_DEF,
                    help="cuántos alumnos se crean/entrenan a la vez (1-{}, por defecto {})".format(HILOS_MAX, HILOS_DEF))
    ap.add_argument("--max-minutos", type=int, default=0,
                    help="parar el trabajo después de N minutos (0 = sin límite)")
    sub = ap.add_subparsers(dest="cmd")
    c = sub.add_parser("crear", help="crear alumnos")
    c.add_argument("cantidad", type=int, nargs="?", default=1)
    c.add_argument("--prefijo", help="inicio del nombre de cada alumno (por defecto MAESTRO_)")
    e = sub.add_parser("entrenar", help="gastar los combates de hoy de todos los alumnos")
    e.add_argument("--registro", action="store_true", help="escribir la salida en registro.txt (para la tarea diaria)")
    p = sub.add_parser("programar", help="entrenar solo cada día (Programador de tareas de Windows)")
    p.add_argument("--hora", default="06:00")
    sub.add_parser("desprogramar", help="quitar el entrenamiento diario")
    es = sub.add_parser("estado", help="ver niveles y combates")
    es.add_argument("--solo-maestro", action="store_true",
                    help="mostrar solo el maestro (rápido aunque haya miles de alumnos)")
    b = sub.add_parser("bucle", help="modo automático")
    b.add_argument("--cada", type=int, default=60, help="minutos entre revisiones (mín. 10)")
    b.add_argument("--nuevos-por-dia", type=int, default=0, help="alumnos nuevos a crear cada día")
    i = sub.add_parser("importar", help="añadir un alumno existente")
    i.add_argument("nombre")
    i.add_argument("token")
    sub.add_parser("navegador", help="código para ver tus alumnos en la web")
    r = sub.add_parser("repartir", help="dividir la lista en N archivos para correr workers en paralelo")
    r.add_argument("--shards", type=int, default=10, help="cuántos archivos crear (por defecto 10)")
    r.add_argument("--salida", default="estado/shard_", help="prefijo de los archivos (por defecto estado/shard_)")
    r.add_argument("--forzar", action="store_true", help="sobrescribir archivos de reparto que ya existan")
    f = sub.add_parser("fusionar", help="juntar los archivos repartidos en la lista principal")
    f.add_argument("--patron", default="estado/shard_*.json", help="patrón de archivos a juntar")
    sb = sub.add_parser("subir", help="crear y entrenar en tubería hasta que el maestro llegue a un nivel")
    sb.add_argument("--nivel", type=int, default=100)
    sb.add_argument("--max", type=int, default=1000, help="máximo de alumnos nuevos")
    sb.add_argument("--hilos-crear", type=int, default=2)
    sb.add_argument("--hilos-entrenar", type=int, default=6)
    sb.add_argument("--prefijo")
    args = ap.parse_args()
    HILOS_DEF = max(1, min(HILOS_MAX, args.hilos))
    LIMITE = time.time() + args.max_minutos * 60 if args.max_minutos and args.max_minutos > 0 else None

    if args.cmd == "entrenar" and args.registro:
        f = open(os.path.join(CARPETA, "registro.txt"), "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = f
        print("===== {} =====".format(datetime.now().strftime("%Y-%m-%d %H:%M")))

    datos = Datos(args.archivo)
    if args.maestro:
        datos.maestro = args.maestro
        datos.guardar()
    if not datos.maestro:
        n = input("¿Cómo se llama tu Bruto (el maestro)? ").strip()
        if not n:
            return
        datos.maestro = n
        datos.guardar()

    try:
        if args.cmd == "crear":
            crear_alumnos(datos, max(1, args.cantidad), args.prefijo)
        elif args.cmd == "entrenar":
            entrenar_todos(datos)
        elif args.cmd == "estado":
            mostrar_estado(datos, args.solo_maestro)
        elif args.cmd == "bucle":
            bucle(datos, max(10, args.cada), max(0, args.nuevos_por_dia))
        elif args.cmd == "importar":
            importar(datos, args.nombre, args.token)
        elif args.cmd == "navegador":
            codigo_navegador(datos)
        elif args.cmd == "repartir":
            repartir(datos, args.shards, args.salida, args.forzar)
        elif args.cmd == "fusionar":
            fusionar(datos, args.patron)
        elif args.cmd == "subir":
            subir_maestro(datos, args.nivel, max(1, args.max), args.hilos_crear, args.hilos_entrenar, args.prefijo)
        elif args.cmd == "programar":
            programar_diario(args.hora)
        elif args.cmd == "desprogramar":
            desprogramar()
        else:
            menu(datos)
    except KeyboardInterrupt:
        print("\nHasta luego.")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        if len(sys.argv) == 1 and sys.stdin and sys.stdin.isatty():
            input("\nOcurrió un error (arriba el detalle). Pulsa Enter para cerrar.")
        sys.exit(1)
