# ElBruto en GitHub Actions (PHI_ldufqsx)

Este repo corre el mismo `elbruto_alumnos.py` que usabas en Colab, pero repartido en
**workers paralelos** de GitHub Actions (10 por defecto, se puede subir a 20).

La idea clave: **cada worker tiene su propio archivo de estado** (`estado/shard_XX.json.enc`).
Nunca dos workers escriben el mismo archivo, así que no hay choques ni pérdida de llaves.
El estado se guarda en el repo (cifrado) después de cada avance, y un job final muestra
el resumen combinado.

```
estado/shard_00.json.enc   <- worker 0
estado/shard_01.json.enc   <- worker 1
...
estado/shard_09.json.enc   <- worker 9
```

---

## 1. Crear el repo

1. Crea un repositorio en GitHub.
2. Sube estos archivos, respetando las carpetas:

```
elbruto_alumnos.py
.github/workflows/elbruto.yml
scripts/worker.sh
scripts/fusionar.sh
.gitignore
.gitattributes
```

Desde PowerShell, dentro de esta carpeta:

```powershell
git init
git add .
git commit -m "ElBruto en GitHub Actions"
git branch -M main
git remote add origin https://github.com/TU_USUARIO/TU_REPO.git
git push -u origin main
```

> **Visibilidad:** si quieres 10–20 workers gratis, el repo tiene que ser **público**
> (los repos públicos tienen minutos ilimitados de Actions; los privados, 2.000 min/mes
> en el plan gratis). Por eso el estado va **cifrado**. Más abajo está la opción privada.

---

## 2. Configurar el secreto de cifrado

En GitHub: **Settings → Secrets and variables → Actions → New repository secret**

- Nombre: `ESTADO_PASS`
- Valor: una clave larga que elijas (por ejemplo, 30+ caracteres). **Guárdala**: sin ella
  no se pueden recuperar las llaves de los alumnos.

Además: **Settings → Actions → General → Workflow permissions** →
**Read and write permissions** → Save. (El bot necesita hacer commit del estado.)

---

## 3. Pasar tus alumnos actuales al repo (una sola vez)

Si ya tienes alumnos en Colab/Drive (`alumnos_PHI_ldufqsx.json`), hay que repartirlos en
10 archivos y cifrarlos antes de subirlos. En **Colab** (tiene Python y openssl):

```python
# 1) Repartir los alumnos en 10 archivos
import json, os
os.chdir("/content/drive/MyDrive/ElBruto")   # la carpeta de alumnos_PHI_ldufqsx.json
RUTA = "alumnos_PHI_ldufqsx.json"
N = 10
d = json.load(open(RUTA, encoding="utf-8"))
os.makedirs("estado", exist_ok=True)
cubos = [{"maestro": d["maestro"], "alumnos": []} for _ in range(N)]
for i, a in enumerate(d["alumnos"]):
    cubos[i % N]["alumnos"].append(a)
for i, c in enumerate(cubos):
    with open(f"estado/shard_{i:02d}.json", "w", encoding="utf-8") as f:
        json.dump(c, f, ensure_ascii=False, indent=2)
print("Listo:", sum(len(c["alumnos"]) for c in cubos), "alumnos en", N, "archivos")
```

```bash
# 2) Cifrar cada archivo con la MISMA clave que pondrás en ESTADO_PASS
CLAVE='tu-clave-larga'
cd /content/drive/MyDrive/ElBruto   # o donde esté la carpeta
for f in estado/shard_*.json; do
  openssl enc -a -aes-256-cbc -pbkdf2 -iter 200000 -salt -in "$f" -out "$f.enc" -pass pass:"$CLAVE"
  rm "$f"
done
ls estado/
```

3. Descarga/arrastra los `estado/shard_*.json.enc` al repo y haz commit:

```powershell
git add estado
git commit -m "estado inicial cifrado"
git push
```

> Si empiezas de cero (sin alumnos), sáltate este paso: el primer worker crea el
> archivo vacío y lo va llenando.

**Alternativa con el script nuevo** (si lo copiaste a la carpeta de Drive):

```bash
python elbruto_alumnos.py --maestro PHI_ldufqsx --archivo alumnos_PHI_ldufqsx.json \
  repartir --shards 10 --salida estado/shard_
```

---

## 4. Ejecutar

Ve a **Actions → ElBruto PHI_ldufqsx → Run workflow**. Opciones:

| Campo | Qué hacer |
|---|---|
| `accion` | `entrenar` (gastar combates), `subir` (crear + entrenar hasta un nivel), `crear`, `estado` |
| `nivel` | nivel objetivo del maestro, solo en `subir` |
| `maximo` | alumnos nuevos **por worker** (con 10 workers, hasta 10 × este número) |
| `hilos` | peticiones simultáneas dentro de cada worker (2–3 está bien) |

Para subir de nivel: `accion=subir`, `nivel=50`, `maximo=100`, `hilos=2`.
Cuando llegue al nivel (o se acabe el cupo), cambia a `accion=entrenar` para el día a día.

El workflow también corre solo **todos los días a las 11:00 UTC** (~07:00–08:00 en Chile)
con `accion=entrenar`.

---

## 5. Pasar de 10 a 20 workers

1. En `.github/workflows/elbruto.yml` agrega los shards que faltan:

```yaml
matrix:
  shard: [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19]
```

y cambia `max-parallel: 10` por `max-parallel: 20`.

2. Para que la carga quede pareja, vuelve a repartir. Si ya tienes `estado/shard_*.json.enc`,
   descífralos, junta todo, reparte en 20 y vuelve a cifrar. En Colab:

```bash
cd /content/drive/MyDrive/ElBruto   # o donde tengas el repo
CLAVE='tu-clave-larga'
mkdir -p estado_plano && cd estado_plano
for f in ../estado/shard_*.json.enc; do
  openssl enc -d -a -aes-256-cbc -pbkdf2 -iter 200000 -in "$f" -out "$(basename "$f" .enc)" -pass pass:"$CLAVE"
done
cd ..
python elbruto_alumnos.py --maestro PHI_ldufqsx --archivo alumnos_union.json fusionar --patron 'estado_plano/shard_*.json'
python elbruto_alumnos.py --maestro PHI_ldufqsx --archivo alumnos_union.json repartir --shards 20 --salida estado/shard_ --forzar
for f in estado/shard_*.json; do
  openssl enc -a -aes-256-cbc -pbkdf2 -iter 200000 -salt -in "$f" -out "$f.enc" -pass pass:"$CLAVE"
  rm "$f"
done
```

> Si no quieres re-repartir, igual funciona: los shards 0–9 siguen con sus alumnos y los
> nuevos se reparten entre los 20. Solo queda un poco desparejo.

---

## 6. Recuperar tus llaves (backup)

El repo solo tiene los `.enc`. Para reconstruir el JSON normal:

```bash
cd /content/drive/MyDrive/ElBruto   # o donde tengas el repo
CLAVE='tu-clave-larga'
mkdir -p estado_plano
for f in estado/shard_*.json.enc; do
  openssl enc -d -a -aes-256-cbc -pbkdf2 -iter 200000 -in "$f" -out "estado_plano/$(basename "$f" .enc)" -pass pass:"$CLAVE"
done
python elbruto_alumnos.py --maestro PHI_ldufqsx --archivo alumnos_recuperados.json fusionar --patron 'estado_plano/shard_*.json'
```

`alumnos_recuperados.json` ya se puede usar en Colab con el notebook de siempre.
Borra `estado_plano/` cuando termines (tiene las llaves en texto plano).

---

## 7. Opción B: repo privado (sin cifrar)

Más simple, pero **no alcanza para 10–20 workers todos los días** con el plan gratis:
GitHub Free da 2.000 minutos/mes en repos privados, y 10 workers durante 30 min ya son
300 minutos por corrida.

Si igual la prefieres:

1. Repo privado.
2. **No** configures `ESTADO_PASS`.
3. Crea la variable **`PERMITIR_PLANO` = `1`** (Settings → Secrets and variables → Actions
   → pestaña **Variables**).
4. El worker guarda `estado/shard_XX.json` en texto plano con `git add -f`.

Nunca mezcles esto con un repo público.

---

## 8. Límites reales (leer antes de escalar)

- **Cloudflare / IPs de datacenter:** los runners de GitHub salen por IPs de Azure, que
  Cloudflare suele mirar con más desconfianza que tu IP de casa. Si el sitio pide
  "soy humano", el programa se detiene (no intenta saltárselo). Eso no se arregla con más
  paralelismo; si pasa seguido, la opción honesta es correrlo desde tu PC o un VPS propio.
- **No corras Colab y GitHub a la vez con los mismos alumnos.** Los combates y los alumnos
  nuevos quedarían repartidos en dos estados distintos y se desincronizan. Elige una sola
  fuente de verdad.
- **Sé amable con el servidor.** Es un proyecto de fans. El objetivo del reparto no es
  martillar más fuerte, sino repartir *alumnos distintos* entre workers. Mantén `hilos=2–3`.
- **Minutos:** repo público = ilimitado; repo privado = 2.000 min/mes.
- **Cron:** GitHub desactiva los workflows programados tras ~60 días sin actividad en el
  repo. Un commit o una corrida manual lo reactivan.
- **Baneos:** automatizar cuentas puede violar las reglas del juego. El riesgo es tuyo.

---

## 9. Estructura

```
elbruto_alumnos.py          programa original + comandos "repartir" y "fusionar"
.github/workflows/elbruto.yml  matriz de 10 workers + resumen diario
scripts/worker.sh           descifra su shard, trabaja, guarda cada 2 min
scripts/fusionar.sh         junta todos los shards y muestra el estado
estado/                     shards cifrados (se crea solo)
```
