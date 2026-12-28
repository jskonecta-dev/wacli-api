from fastapi import FastAPI, Request, Query, UploadFile, File, Body, HTTPException, Depends, Header
from fastapi.responses import JSONResponse, Response, FileResponse, PlainTextResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
import tempfile
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import psycopg2
from psycopg2.extras import RealDictCursor
from datetime import datetime, timedelta, timezone
from openai import OpenAI
import numpy as np
import os
from pwdlib import PasswordHash
import jwt
import difflib
import re
import codecs
from PIL import Image
import csv
import io
from analizador_i2 import ejecutar_analizador, limpiar_chats_inmobiliarios
from generador_matches import generar_matches
from zonas import poblar_zonas, geocodificar_zonas, actualizar_coordenadas_oportunidades, distancia_km, geocodificar_zonas, actualizar_zonas_referencia
from matches import cerrar_match, descartar_match, consultar_oportunidades
import matches
from pipeline import actualizar_oportunidades
import json
from duplicados import evaluar_duplicado_comercial, registrar_duplicado_comercial
from duplicados import verificar_bloqueo_duplicado, reportar_duplicado_manual
from duplicados import validar_reporte_duplicado_manual
from duplicados import verificar_evidencias_reporte_manual
from duplicados import (
    listar_reportes_pendientes_gerente,
    obtener_expediente_gerente
)
from duplicados import registrar_decision_gerente


client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
app = FastAPI()
app.mount("/static", StaticFiles(directory="static"), name="static")

#------------------------------------------
# limpiar chats inmobiliarios
#------------------------------------------
@app.get("/limpiar_chats_inmobiliarios")
def limpiar_chats_inmobiliarios_endpoint():
    return limpiar_chats_inmobiliarios()
# -----------------------------
# MIDDLEWARE NO CACHE
# -----------------------------
@app.middleware("http")
async def no_cache_middleware(request: Request, call_next):
    response: Response = await call_next(request)
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response
# -----------------------------
# CONSULTAR OPORTUNIDADES EN MATCHES y con filtros
# -----------------------------
@app.get("/consultar_oportunidades")
def endpoint_consultar_oportunidades(
    nivel: str = Query(None)
):
    return consultar_oportunidades(nivel)
# -----------------------------
# GET LATITUD Y LONGITUD DE ZONAS
# -----------------------------
@app.get("/geocodificar_zonas")
def geocodificar_zonas_endpoint():
    return geocodificar_zonas()
@app.get("/poblar_zonas")
def poblar_zonas_endpoint():
    return poblar_zonas()
@app.get("/actualizar_coordenadas")
def actualizar_coordenadas_endpoint():
    return actualizar_coordenadas_oportunidades()
@app.get("/test_distancia")
def test_distancia():
    distancia = distancia_km(
        25.8195, -80.3553,   # Doral
        26.1004, -80.3998    # Weston
    )
    return {
        "distancia_km": round(distancia, 2)
    }
# -----------------------------
# modelos Pydantic
# -----------------------------
class DecisionGerenteRequest(BaseModel):
    decision: str
    motivo_decision: str
# -----------------------------
# CONEXIÓN A NEON
# -----------------------------
def get_conn():
    return psycopg2.connect(
        host=os.getenv("PGHOST"),
        database=os.getenv("PGDATABASE"),
        user=os.getenv("PGUSER"),
        password=os.getenv("PGPASSWORD"),
        port=os.getenv("PGPORT"),
        sslmode="require"
    )
#------------------------------
# inicializar password admin
#------------------------------
def inicializar_password_admin():
    password = os.getenv("ADMIN_INITIAL_PASSWORD")
    if not password:
        return
    conn = None
    cur = None
    try:
        conn = get_conn()
        cur = conn.cursor()
        cur.execute("""
            SELECT password_hash
            FROM usuarios_autorizados
            WHERE id = 1
              AND usuario = 'jaime'
              AND rol = 'ADMIN'
              AND activo = TRUE
        """)
        fila = cur.fetchone()
        if fila is None:
            raise RuntimeError("Administrador no encontrado")
        if fila[0] is not None:
            return
        password_hash = PasswordHash.recommended().hash(password)
        cur.execute("""
            UPDATE usuarios_autorizados
            SET password_hash = %s
            WHERE id = 1
              AND usuario = 'jaime'
              AND password_hash IS NULL
        """, (password_hash,))
        conn.commit()
    except Exception:
        if conn:
            conn.rollback()
        raise
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()

# -----------------------------
# REPARAR UTF-8
# -----------------------------
def reparar_utf8(texto):
    if not texto:
        return texto
    try:
        return texto.encode("latin1").decode("utf8")
    except:
        pass
    try:
        return codecs.decode(texto.encode("latin1", errors="ignore"), "utf-8", errors="ignore")
    except:
        pass
    try:
        return texto.encode("latin1", errors="ignore").decode("utf-16", errors="ignore")
    except:
        pass
    try:
        return texto.encode("cp1252", errors="ignore").decode("utf-8", errors="ignore")
    except:
        pass
    return texto
# -----------------------------
# DETECTAR PAGO MÓVIL (TEXTO)
# -----------------------------
def es_pago_movil(texto: str):
    if not texto:
        return False
    texto = texto.lower()
    # Palabras clave reales de comprobantes venezolanos
    claves = [
        "pago movil", "pago móvil", "pagomovil", "pago por móvil",
        "transferencia móvil", "transferencia", "transferido",
        "pago hecho", "pago por", "pago listo", "pago recibido",
        "ref", "referencia", "bs", "bolívares",
        "bdv", "banesco", "bancamiga", "provincial", "mercantil",
        "te envié", "te envie", "te mandé", "te mande",
        "servicios", "ahí va", "ahi va"
    ]
    return any(c in texto for c in claves)
# -----------------------------
# actualizar_zonas_referencia
# -----------------------------
@app.get("/actualizar_zonas_referencia")
def actualizar_zonas_referencia_endpoint():
    return actualizar_zonas_referencia()
# -----------------------------
# actualizar oportunidades
# -----------------------------
@app.get("/actualizar_oportunidades")
def actualizar_oportunidades_endpoint():
    return actualizar_oportunidades()
# -----------------------------
# generar matches
# -----------------------------
@app.get("/debug_matches")
def debug_matches():
    return generar_matches()
# -----------------------------
# CERRAR MATCH
# -----------------------------
@app.get("/cerrar_match")
def cerrar_match_endpoint(
    id_match: int,
    tipo_cierre: str,
    monto_cierre: float
):
    return cerrar_match(
        id_match,
        tipo_cierre,
        monto_cierre
    )
# -----------------------------
# OCR REAL PARA COMPROBANTES
# -----------------------------
def extraer_datos_soporte(local_path):
    if not local_path:
        return {
            "telefono": "",
            "monto": "",
            "referencia": "",
            "banco": "",
            "texto_ocr": "",
            "imagen": ""
        }
    try:
        with open(local_path, "rb") as img_file:
            contenido = img_file.read()
        respuesta = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "input_image", "image": contenido},
                        {
                            "type": "text",
                            "text": "Extrae teléfono, monto, banco y referencia del comprobante."
                        }
                    ]
                }
            ]
        )
        texto = str(respuesta.choices[0].message.content)
    except Exception as e:
        print(f"Error OCR: {e}")
        texto = ""
@app.get("/test")
def test():
    return {"ok": True}


# ============================
# EXTRACTORES DE PAGO MÓVIL
# ============================
# Detecta si un mensaje es pago móvil
def es_pago_movil(texto):
    if texto is None:
        return False
    patrones = [
        r"pago móvil",
        r"pagomovil",
        r"pago por móvil",
        r"transferencia móvil",
        r"pago digital",
        r"banco",
        r"bs",
        r"bolívares",
        r"ref\.",
        r"referencia"
    ]
    return any(re.search(p, texto.lower()) for p in patrones)
# Extrae teléfono
def extraer_telefono(texto):
    if not texto:
        return ""
    m = re.search(r"(04\d{9})", texto)
    return m.group(1) if m else ""
# Extrae monto
def extraer_monto(texto):
    if not texto:
        return ""
    m = re.search(r"(\d{1,3}(?:\.\d{3})*,\d{2})", texto)
    return m.group(1) if m else ""
# Extrae referencia
def extraer_referencia(texto):
    if not texto:
        return ""
    m = re.search(r"(ref\.?\s*\d+)", texto.lower())
    return m.group(1) if m else ""
# Extrae banco
def extraer_banco(texto):
    if not texto:
        return ""
    bancos = ["provincial", "venezuela", "banesco", "mercantil", "bod", "bancaribe"]
    for b in bancos:
        if b in texto.lower():
            return b.capitalize()
    return ""
# -----------------------------
# encuentra matches inmobiliarios
# -----------------------------
@app.get("/debug_matches")
def debug_matches():
    return generar_matches()
# -----------------------------
# debug analizador inmobiliario
# -----------------------------
@app.get("/debug_inmobiliario")
def debug_inmobiliario():
    return ejecutar_analizador()
# -----------------------------
# SELECCIONAR CHAT
# -----------------------------
@app.get("/seleccionar_chat")
async def seleccionar_chat():
    try:
        conn = get_conn()
        cur = conn.cursor()
        cur.execute("SELECT DISTINCT chat_name FROM messages ORDER BY chat_name ASC;")
        rows = cur.fetchall()
        chats = [row[0] for row in rows]
        cur.close()
        conn.close()
        return JSONResponse(content=chats)
    except Exception as e:
        return JSONResponse(content={"error": str(e)}, status_code=500)
# -----------------------------
# MENSAJES CHAT (GET)
# -----------------------------
@app.get("/mensajes_chat")
def mensajes_chat(chat: str, desde: str, hasta: str):
    try:
        fecha_desde = datetime.fromisoformat(desde)
        fecha_hasta = datetime.fromisoformat(hasta)
    except:
        return JSONResponse({"mensaje": "Formato de fecha inválido"}, status_code=400)
    from_ts = int(fecha_desde.timestamp())
    to_ts = int(fecha_hasta.timestamp())
    conn = get_conn()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("""
        SELECT message_id, chat_name, sender_name, ts, text, local_path
        FROM messages
        WHERE chat_name ILIKE %s
        AND ts BETWEEN %s AND %s
        ORDER BY ts ASC;
    """, (f"%{chat}%", from_ts, to_ts))
    rows = cur.fetchall()
    cur.close()
    conn.close()
    for msg in rows:
        msg["text"] = reparar_utf8(msg["text"])
    return rows
# -----------------------------
# MI NÚMERO DE TELÉFONO (ENV)
# -----------------------------
MI_TELEFONO = os.getenv("MI_TELEFONO", "")
MI_TELEFONO_LIMPIO = MI_TELEFONO.replace("-", "").strip()
# -----------------------------
# PAGOMOVIL CSV — VERSIÓN CORREGIDA
# -----------------------------
@app.get("/pagomovil_csv")
def pagomovil_csv(chat: str, desde: str, hasta: str):
    # Validación de fechas
    try:
        fecha_desde = datetime.fromisoformat(desde)
        fecha_hasta = datetime.fromisoformat(hasta)
    except:
        return JSONResponse(
            {"mensaje": "Formato de fecha inválido. Use YYYY-MM-DD."},
            status_code=400
        )
    from_ts = int(fecha_desde.timestamp())
    to_ts = int(fecha_hasta.timestamp())
    # Buscar mensajes del chat
    conn = get_conn()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("""
        SELECT ts, text, local_path
        FROM messages
        WHERE chat_name ILIKE %s
        AND ts BETWEEN %s AND %s
        ORDER BY ts ASC;
    """, (f"%{chat}%", from_ts, to_ts))
    rows = cur.fetchall()
    cur.close()
    conn.close()
    if not rows:
        return JSONResponse(
            {"mensaje": "No se encontraron mensajes para ese chat en ese rango de fechas."},
            status_code=404
        )
    # Reparar UTF‑8
    for msg in rows:
        msg["text"] = reparar_utf8(msg["text"])
    # Detectar pagos móviles
    pagos = [msg for msg in rows if es_pago_movil(msg["text"])]
    if not pagos:
        return JSONResponse(
            {"mensaje": "No se detectaron pagos móviles en ese rango de fechas."},
            status_code=404
        )
    # Crear CSV
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Fecha", "Operacion", "Telefono", "Monto", "Banco", "Concepto", "TipoPago"])
    for p in pagos:
        texto = p["text"]
        telefono = extraer_telefono(texto)
        # Determinar si es entrante o saliente
        telefono_limpio = telefono.replace("-", "")
        tipo_pago = "Entrante" if telefono_limpio == MI_TELEFONO_LIMPIO else "Saliente"
        # OCR si hay imagen
        if p["local_path"]:
            datos = extraer_datos_soporte(p["local_path"])
        else:
            datos = extraer_datos_soporte(None)
        # Fecha desde ts
        fecha = datetime.fromtimestamp(p["ts"]).strftime("%Y-%m-%d")
        operacion = datos["referencia"]
        monto = datos["monto"]
        banco = datos["banco"]
        concepto = datos.get("concepto", "")
        # Solo imprimir si está completo
        if fecha and operacion and telefono and monto:
            writer.writerow([fecha, operacion, telefono, monto, banco, concepto, tipo_pago])
    csv_data = output.getvalue()
    return PlainTextResponse(csv_data, media_type="text/plain")
# -----------------------------
# PAGOMOVIL JSON — VERSIÓN CORREGIDA
# -----------------------------
@app.get("/pagomovil_json")
def pagomovil_json(request: Request, chat: str, desde: str, hasta: str):
    # Obtener el número del usuario desde la cookie (login)
    usuario_celular = request.cookies.get("usuario_celular", "")
    if not usuario_celular:
        return {"error": "Usuario no autenticado"}
    usuario_celular = usuario_celular.replace("-", "").replace(" ", "").strip()
    # Convertir fechas
    try:
        fecha_desde = datetime.strptime(desde, "%Y-%m-%d")
        fecha_hasta = datetime.strptime(hasta, "%Y-%m-%d")
    except:
        return {"error": "Formato de fecha inválido"}
    from_ts = int(fecha_desde.timestamp())
    to_ts = int(fecha_hasta.timestamp())
    # Obtener mensajes reales desde la tabla REAL "messages"
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT ts, text, local_path
        FROM messages
        WHERE chat_name = %s
        AND ts BETWEEN %s AND %s
        ORDER BY ts ASC
    """, (chat, from_ts, to_ts))
    rows = cur.fetchall()
    cur.close()
    conn.close()
    resultados = []
    # --- PROCESAR MENSAJES ---
    for ts, mensaje, local_path in rows:
        # Fecha desde UNIX → YYYY-MM-DD
        fecha = datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
        # Extraer datos desde texto
        telefono = extraer_telefono(mensaje)
        monto = extraer_monto(mensaje)
        operacion = extraer_operacion(mensaje)
        banco = extraer_banco(mensaje)
        concepto = extraer_concepto(mensaje)
        # OCR si hay imagen
        if local_path:
            datos = extraer_datos_soporte(local_path)
            telefono = telefono or datos["telefono"]
            monto = monto or datos["monto"]
            operacion = operacion or datos["referencia"]
            banco = banco or datos["banco"]
            concepto = concepto or datos.get("concepto", "")
        # Clasificación Entrante / Saliente
        telefono_limpio = telefono.replace("-", "").strip()
        tipo_pago = "Entrante" if telefono_limpio == usuario_celular else "Saliente"
        resultados.append({
            "fecha": fecha,
            "operacion": operacion,
            "telefono": telefono,
            "monto": monto,
            "banco": banco,
            "concepto": concepto,
            "tipo_pago": tipo_pago,
            "texto": mensaje,
            "imagen": bool(local_path)
        })
    return resultados
@app.get("/pagos", response_class=HTMLResponse)
def pagos():
    html = (
        "<!DOCTYPE html>"
        "<html>"
        "<head>"
        "<title>Pagos Móviles</title>"
        "<style>"
        "body { font-family: Arial; padding: 20px; }"
        "table { width: 100%; border-collapse: collapse; margin-top: 20px; }"
        "th, td { border: 1px solid #ccc; padding: 8px; text-align: left; }"
        "th { background: #f0f0f0; }"
        "input, select { padding: 8px; margin: 5px; }"
        "button { padding: 10px 15px; margin: 5px; }"
        "</style>"
        "</head>"
        "<body>"
        "<h2>Resumen de Pagos Móviles</h2>"
        "<label>Chat:</label>"
        "<select id='chat'></select>"
        "<br>"
        "<label>Desde:</label>"
        "<input type='date' id='desde'>"
        "<label>Hasta:</label>"
        "<input type='date' id='hasta'>"
        "<button onclick='buscarPagos()'>Buscar</button>"
        "<button onclick='exportarCSV()'>Exportar CSV</button>"
        "<table id='tabla'>"
        "<thead>"
        "<tr>"
        "<th>Fecha</th>"
        "<th>Operación</th>"
        "<th>Teléfono</th>"
        "<th>Monto</th>"
        "<th>Banco</th>"
        "<th>Concepto</th>"
        "<th>Tipo</th>"
        "</tr>"
        "</thead>"
        "<tbody></tbody>"
        "</table>"
        "<script>"
        "let datosGlobales = [];"
        "async function cargarChats() {"
        "    let res = await fetch('/seleccionar_chat');"
        "    let chats = await res.json();"
        "    let sel = document.getElementById('chat');"
        "    sel.innerHTML = '';"
        "    chats.forEach(c => {"
        "        let opt = document.createElement('option');"
        "        opt.value = c;"
        "        opt.textContent = c;"
        "        sel.appendChild(opt);"
        "    });"
        "}"
        "async function buscarPagos() {"
        "    let chat = document.getElementById('chat').value;"
        "    let desde = document.getElementById('desde').value;"
        "    let hasta = document.getElementById('hasta').value;"
        "    let url = `/pagomovil_json?chat=${chat}&desde=${desde}&hasta=${hasta}`;"
        "    let res = await fetch(url);"
        "    let datos = await res.json();"
        "    datosGlobales = datos;"
        "    let tbody = document.querySelector('#tabla tbody');"
        "    tbody.innerHTML = '';"
        "    datos.forEach(p => {"
        "        let tr = document.createElement('tr');"
        "        tr.innerHTML = "
        "            `<td>${p.fecha}</td>` +"
        "            `<td>${p.operacion}</td>` +"
        "            `<td>${p.telefono}</td>` +"
        "            `<td>${p.monto}</td>` +"
        "            `<td>${p.banco}</td>` +"
        "            `<td>${p.concepto}</td>` +"
        "            `<td>${p.tipo_pago}</td>`;"
        "        tbody.appendChild(tr);"
        "    });"
        "}"
        "function exportarCSV() {"
        "    if (datosGlobales.length === 0) { alert('No hay datos para exportar.'); return; }"
        "    let encabezados = 'Fecha,Operacion,Telefono,Monto,Banco,Concepto,TipoPago\\n';"
        "    let filas = datosGlobales.map(p => "
        "        `${p.fecha},${p.operacion},${p.telefono},${p.monto},${p.banco},${p.concepto},${p.tipo_pago}`"
        "    ).join('\\n');"
        "    let contenido = encabezados + filas;"
        "    let blob = new Blob([contenido], { type: 'text/csv' });"
        "    let url = URL.createObjectURL(blob);"
        "    let a = document.createElement('a');"
        "    a.href = url;"
        "    a.download = 'pagos_moviles.csv';"
        "    a.click();"
        "    URL.revokeObjectURL(url);"
        "}"
        "cargarChats();"
        "</script>"
        "</body>"
        "</html>"
    )
    return HTMLResponse(html)
@app.get("/debug_chat")
def debug_chat(chat: str):
    conn = get_conn()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("""
        SELECT message_id, chat_name, sender_name, ts, text, local_path
        FROM messages
        WHERE chat_name ILIKE %s
        ORDER BY ts DESC
        LIMIT 50;
    """, (f"%{chat}%",))
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return rows
@app.get("/debug_raw")
def debug_raw(id: int):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT text FROM messages WHERE message_id = %s", (id,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return {"raw": row[0]}
# -----------------------------
# EMBEDDINGS
# -----------------------------
@app.get("/crear_tabla_embeddings")
def crear_tabla():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS message_embeddings (
            message_id INT PRIMARY KEY,
            text TEXT,
            chat_name TEXT,
            sender_name TEXT,
            ts BIGINT,
            precioVenta INT,
            alquiler INT,
            ubicacion TEXT,
            tipo_inmueble TEXT,
            metraje INT,
            descripcion TEXT,
            embedding BYTEA
        );
    """)
    conn.commit()
    conn.close()
    return {"status": "tabla creada"}
# -----------------------------
# BÚSQUEDA SEMÁNTICA
# -----------------------------
@app.get("/buscar_semantico")
def buscar_semantico(q: str, k: int = 10):
    try:
        query_emb = client.embeddings.create(
            model="text-embedding-3-small",
            input=q
        ).data[0].embedding
        query_str = "[" + ",".join(str(x) for x in query_emb) + "]"
        conn = get_conn()
        cur = conn.cursor()
        cur.execute("""
            SELECT message_id, text, chat_name, sender_name, ts,
                   precioVenta, alquiler, ubicacion, tipo_inmueble, metraje, descripcion,
                   (embedding <-> %s::vector) AS distancia
            FROM message_embeddings
            ORDER BY embedding <-> %s::vector
            LIMIT %s
        """, (query_str, query_str, k))
        rows = cur.fetchall()
        conn.close()
        resultados = []
        for r in rows:
            resultados.append({
                "message_id": r[0],
                "text": r[1],
                "chat": r[2],
                "sender": r[3],
                "ts": r[4],
                "precioVenta": r[5],
                "alquiler": r[6],
                "ubicacion": r[7],
                "tipo_inmueble": r[8],
                "metraje": r[9],
                "descripcion": r[10],
                "similaridad": float(1 - r[11])
            })
        return {"query": q, "resultados": resultados}
    except Exception as e:
        return {"error": str(e)}
# -----------------------------
# BÚSQUEDA AVANZADA
# -----------------------------
@app.get("/buscar_avanzado")
def buscar_avanzado(
    q: str = "",
    precio_min: int = Query(None),
    precio_max: int = Query(None),
    ubicacion: str = Query(None),
    tipo: str = Query(None),
    metraje_min: int = Query(None),
    metraje_max: int = Query(None),
    k: int = 10
    ):
    try:
        query_emb = client.embeddings.create(
            model="text-embedding-3-small",
            input=q
        ).data[0].embedding
        query_str = "[" + ",".join(str(x) for x in query_emb) + "]"
        conn = get_conn()
        cur = conn.cursor()
        filtros = []
        params = []
        if precio_min is not None:
            filtros.append("precioVenta >= %s")
            params.append(precio_min)
        if precio_max is not None:
            filtros.append("precioVenta <= %s")
            params.append(precio_max)
        if ubicacion:
            filtros.append("LOWER(ubicacion) = LOWER(%s)")
            params.append(ubicacion)
        if tipo:
            filtros.append("LOWER(tipo_inmueble) = LOWER(%s)")
            params.append(tipo)
        if metraje_min is not None:
            filtros.append("metraje >= %s")
            params.append(metraje_min)
        if metraje_max is not None:
            filtros.append("metraje <= %s")
            params.append(metraje_max)
        where_clause = ""
        if filtros:
            where_clause = "WHERE " + " AND ".join(filtros)
        sql = f"""
            SELECT message_id, text, chat_name, sender_name, ts,
                   precioVenta, alquiler, ubicacion, tipo_inmueble, metraje, descripcion,
                   (embedding <-> %s::vector) AS distancia
            FROM message_embeddings
            {where_clause}
            ORDER BY embedding <-> %s::vector
            LIMIT 50
        """
        if params:
            cur.execute(sql, [query_str] + params + [query_str])
        else:
            cur.execute(sql, [query_str, query_str])
        rows = cur.fetchall()
        conn.close()
        resultados = []
        for r in rows:
            distancia = float(r[11])
            similitud = 1 - distancia
            resultados.append({
                "message_id": r[0],
                "text": r[1],
                "chat": r[2],
                "sender": r[3],
                "ts": r[4],
                "precioVenta": r[5],
                "alquiler": r[6],
                "ubicacion": r[7],
                "tipo_inmueble": r[8],
                "metraje": r[9],
                "descripcion": r[10],
                "similaridad": similitud
            })
        resultados.sort(key=lambda x: x["similaridad"], reverse=True)
        return {"query": q, "resultados": resultados[:k]}
    except Exception as e:
        return {"error": str(e)}
# --- otros endpoints, routers, lógica ---
@app.get("/auditoria")
def descargar_csv():
    return FileResponse("auditoria.csv", media_type="text/csv", filename="auditoria.csv")
@app.get("/debug_imagenes")
def debug_imagenes(chat: str):
    try:
        if not chat:
            return {"error": "Debes enviar ?chat=NombreDelChat"}
        conn = get_conn()
        cur = conn.cursor()
        # Contar imágenes reales en la tabla correcta
        cur.execute("""
            SELECT COUNT(*)
            FROM messages
            WHERE chat_name ILIKE %s
            AND local_path IS NOT NULL
        """, (f"%{chat}%",))
        cantidad = cur.fetchone()[0]
        cur.close()
        conn.close()
        return {
            "chat": chat,
            "capturas": cantidad
        }
    except Exception as e:
        return {"error": str(e)}
@app.get("/debug_tablas")
def debug_tablas():
    try:
        conn = get_conn()
        cur = conn.cursor()
        cur.execute("""
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema='public'
        """)
        tablas = [t[0] for t in cur.fetchall()]
        cur.close()
        conn.close()
        return {"tablas": tablas}
    except Exception as e:
        return {"error": str(e)}
#-----------------------------------------
# guardar chats inmobiliarios
#-----------------------------------------
@app.post("/guardar_chats_inmobiliarios")
async def guardar_chats_inmobiliarios(request: Request):
    try:
        body = await request.body()
        data = json.loads(body.decode())
        conn = get_conn()
        cur = conn.cursor()
        chats = data.get("chats", [])
        for chat in chats:
            cur.execute(
                """
                INSERT INTO chats_inmobiliarios (nombre_chat)
                VALUES (%s)
                ON CONFLICT (nombre_chat) DO NOTHING
                """,
                (chat,)
            )
        conn.commit()
        cur.close()
        conn.close()
        return {
            "guardados": len(chats)
        }
    except Exception as e:
        return {"error": str(e)}

#--------------------------------------------
# estadisticas inmobiliarias
#--------------------------------------------
@app.get("/estadisticas_matches")
def estadisticas_matches():
    try:
        conn = get_conn()
        cur = conn.cursor()

        # Estados
        cur.execute("""
            SELECT
                estado,
                COUNT(*)
            FROM matches
            GROUP BY estado
        """)
        estados = cur.fetchall()

        nuevas = 0
        cerradas = 0
        descartadas = 0

        for estado, cantidad in estados:
            if estado == "NUEVA":
                nuevas = cantidad
            elif estado == "CERRADA":
                cerradas = cantidad
            elif estado == "DESCARTADA":
                descartadas = cantidad

        total = nuevas + cerradas + descartadas

        if total > 0:
            porcentaje_nuevas = round((nuevas / total) * 100, 1)
            porcentaje_cerradas = round((cerradas / total) * 100, 1)
            porcentaje_descartadas = round((descartadas / total) * 100, 1)
            efectividad = round((cerradas / total) * 100, 1)
        else:
            porcentaje_nuevas = 0
            porcentaje_cerradas = 0
            porcentaje_descartadas = 0
            efectividad = 0

        # Niveles activos
        cur.execute("""
            SELECT
                nivel,
                COUNT(*)
            FROM matches
            WHERE estado = 'NUEVA'
            GROUP BY nivel
        """)
        niveles = cur.fetchall()

        muy_alta = 0
        alta = 0
        posible = 0

        for nivel, cantidad in niveles:
            if nivel == "MUY ALTA":
                muy_alta = cantidad
            elif nivel == "ALTA":
                alta = cantidad
            elif nivel == "POSIBLE":
                posible = cantidad

        total_activas = muy_alta + alta + posible

        if total_activas > 0:
            porcentaje_muy_alta = round((muy_alta / total_activas) * 100, 1)
            porcentaje_alta = round((alta / total_activas) * 100, 1)
            porcentaje_posible = round((posible / total_activas) * 100, 1)
        else:
            porcentaje_muy_alta = 0
            porcentaje_alta = 0
            porcentaje_posible = 0

        cur.close()
        conn.close()

        return {
            "total_matches": total,
            "nuevas": nuevas,
            "cerradas": cerradas,
            "descartadas": descartadas,
            "porcentaje_nuevas": porcentaje_nuevas,
            "porcentaje_cerradas": porcentaje_cerradas,
            "porcentaje_descartadas": porcentaje_descartadas,
            "efectividad": efectividad,
            "activas": total_activas,
            "muy_alta": muy_alta,
            "alta": alta,
            "posible": posible,
            "porcentaje_muy_alta": porcentaje_muy_alta,
            "porcentaje_alta": porcentaje_alta,
            "porcentaje_posible": porcentaje_posible
        }

    except Exception as e:
        return {"error": str(e)}
#------------------------------------------
#consultar chats inmobiliarios
#------------------------------------------
@app.get("/consultar_chats_inmobiliarios")
def consultar_chats_inmobiliarios():

    conn = get_conn()
    cur = conn.cursor()

    cur.execute("""
        SELECT nombre_chat
        FROM chats_inmobiliarios
        ORDER BY nombre_chat
    """)

    filas = cur.fetchall()

    chats = [fila[0] for fila in filas]

    cur.close()
    conn.close()

    return {
        "cantidad": len(chats),
        "chats": chats
    }
# ==========================================
# AUTENTICACION DE USUARIOS
# ==========================================
password_hasher = PasswordHash.recommended()
class LoginRequest(BaseModel):
    usuario: str
    password: str
@app.post("/login")
def login(datos: LoginRequest):
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT
                id,
                nombre,
                usuario,
                rol,
                activo,
                chat_name,
                password_hash
            FROM usuarios_autorizados
            WHERE usuario = %s
        """, (datos.usuario,))
        fila = cur.fetchone()
    finally:
        conn.close()
    error_credenciales = HTTPException(
        status_code=401,
        detail="Usuario o contraseña incorrectos"
    )
    if not fila:
        raise error_credenciales
    (
        id_usuario,
        nombre,
        usuario,
        rol,
        activo,
        chat_name,
        hash_guardado
    ) = fila
    if not activo or not hash_guardado:
        raise error_credenciales
    try:
        password_correcto = password_hasher.verify(
            datos.password,
            hash_guardado
        )
    except (ValueError, TypeError):
        raise error_credenciales
    if not password_correcto:
        raise error_credenciales
    jwt_secret = os.getenv("JWT_SECRET")
    if not jwt_secret:
        raise HTTPException(
            status_code=503,
            detail="Autenticación no configurada"
        )
    vencimiento = datetime.now(timezone.utc) + timedelta(
        minutes=60
    )
    token = jwt.encode(
        {
            "sub": str(id_usuario),
            "exp": vencimiento
        },
        jwt_secret,
        algorithm="HS256"
    )
    return {
        "mensaje": "Acceso autorizado",
        "access_token": token,
        "token_type": "bearer",
        "usuario": usuario,
        "nombre": nombre,
        "rol": rol,
        "chat_name": chat_name
    }
# ==========================================
# IDENTIFICAR USUARIO AUTENTICADO
# ==========================================
seguridad_comercial = HTTPBearer(auto_error=False)
def obtener_usuario_actual(
    credenciales: HTTPAuthorizationCredentials = Depends(seguridad_comercial)
):

    error_acceso = HTTPException(
        status_code=401,
        detail="Sesion no valida o caducada"
    )

    if credenciales is None:
        raise error_acceso

    clave = os.getenv("JWT_SECRET")

    if not clave:
        raise HTTPException(
            status_code=503,
            detail="Autenticacion no configurada"
        )

    try:
        datos = jwt.decode(
            credenciales.credentials,
            clave,
            algorithms=["HS256"]
        )

        id_usuario = int(datos["sub"])

    except (jwt.InvalidTokenError, ValueError, TypeError, KeyError):
        raise error_acceso

    conn = get_conn()

    try:
        cur = conn.cursor()

        cur.execute("""
            SELECT id, usuario, nombre, rol, activo
            FROM usuarios_autorizados
            WHERE id = %s
        """, (id_usuario,))

        usuario = cur.fetchone()

    finally:
        conn.close()

    if not usuario:
        raise error_acceso

    if not usuario[4]:
        raise error_acceso

    return {
        "id": usuario[0],
        "usuario": usuario[1],
        "nombre": usuario[2],
        "rol": usuario[3]
    }
@app.get("/verificar_token")
def verificar_token(authorization: str | None = Header(default=None)):

    if not authorization:
        raise HTTPException(
            status_code=401,
            detail="Token no proporcionado"
        )

    partes = authorization.split()

    if len(partes) != 2 or partes[0].lower() != "bearer":
        raise HTTPException(
            status_code=401,
            detail="Formato de autorización incorrecto"
        )

    token = partes[1]

    jwt_secret = os.getenv("JWT_SECRET")

    if not jwt_secret:
        raise HTTPException(
            status_code=503,
            detail="Autenticación no configurada"
        )

    try:
        datos = jwt.decode(
            token,
            jwt_secret,
            algorithms=["HS256"],
            options={"require": ["sub", "exp"]}
        )

        id_usuario = int(datos["sub"])

    except (jwt.InvalidTokenError, ValueError, TypeError, KeyError):
        raise HTTPException(
            status_code=401,
            detail="Token inválido o vencido"
        )

    conn = get_conn()

    try:
        cur = conn.cursor()

        cur.execute("""
            SELECT usuario, nombre, rol
            FROM usuarios_autorizados
            WHERE id = %s AND activo = TRUE
        """, (id_usuario,))

        fila = cur.fetchone()

    finally:
        conn.close()

    if not fila:
        raise HTTPException(
            status_code=401,
            detail="Usuario no autorizado"
        )

    usuario, nombre, rol = fila

    return {
        "mensaje": "Token válido",
        "usuario": usuario,
        "nombre": nombre,
        "rol": rol
    }
# ==========================================
# REGISTRO DE AGENTES INMOBILIARIOS
# Solo administradores
# ==========================================

from fastapi import Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

seguridad_registro = HTTPBearer(auto_error=False)


class RegistroUsuario(BaseModel):
    nombre: str
    usuario: str
    chat_name: str
    password: str


@app.post("/registrar_usuario")
def registrar_usuario(
    datos: RegistroUsuario,
    credenciales: HTTPAuthorizationCredentials = Depends(seguridad_registro)
):

    # 1. Comprobar autorización
    if credenciales is None:
        raise HTTPException(
            status_code=401,
            detail="Token requerido"
        )

    token = credenciales.credentials

    jwt_secret = os.getenv("JWT_SECRET")

    if not jwt_secret:
        raise HTTPException(
            status_code=503,
            detail="Autenticación no configurada"
        )

    # 2. Verificar token JWT
    try:
        payload = jwt.decode(
            token,
            jwt_secret,
            algorithms=["HS256"],
            options={"require": ["sub", "exp"]}
        )

        id_admin = int(payload["sub"])

    except (jwt.InvalidTokenError, ValueError, TypeError, KeyError):
        raise HTTPException(
            status_code=401,
            detail="Token inválido o vencido"
        )

    # 3. Validar los datos del nuevo usuario
    import re

    nombre = datos.nombre.strip()
    usuario = datos.usuario.strip().lower()
    chat_name = datos.chat_name.strip()

    if not nombre or not chat_name:
        raise HTTPException(
            status_code=400,
            detail="Nombre y chat son obligatorios"
        )

    if not re.fullmatch(r"[a-z0-9_]{3,40}", usuario):
        raise HTTPException(
            status_code=400,
            detail="Usuario inválido"
        )

    if len(datos.password) < 12:
        raise HTTPException(
            status_code=400,
            detail="La contraseña debe tener al menos 12 caracteres"
        )

    # 4. Conectar con Neon
    conn = get_conn()

    try:
        cur = conn.cursor()

        # Comprobar que quien registra es ADMIN
        cur.execute("""
            SELECT rol
            FROM usuarios_autorizados
            WHERE id = %s AND activo = TRUE
        """, (id_admin,))

        admin = cur.fetchone()

        if not admin or admin[0] != "ADMIN":
            raise HTTPException(
                status_code=403,
                detail="Solo administradores pueden registrar usuarios"
            )

        # Comprobar si el usuario ya existe
        cur.execute("""
            SELECT id
            FROM usuarios_autorizados
            WHERE LOWER(usuario) = %s
        """, (usuario,))

        if cur.fetchone():
            raise HTTPException(
                status_code=409,
                detail="El usuario ya existe"
            )

        # 5. Proteger contraseña con Argon2
        password_hash = password_hasher.hash(
            datos.password
        )

        # 6. Registrar agente
        cur.execute("""
            INSERT INTO usuarios_autorizados
            (
                nombre,
                usuario,
                chat_name,
                rol,
                activo,
                password_hash,
                fecha_registro
            )
            VALUES
            (
                %s, %s, %s, %s, TRUE, %s, NOW()
            )
            RETURNING id
        """, (
            nombre,
            usuario,
            chat_name,
            "AGENTE",
            password_hash
        ))

        nuevo_id = cur.fetchone()[0]

        conn.commit()

        return {
            "mensaje": "Usuario registrado correctamente",
            "id": nuevo_id,
            "usuario": usuario,
            "nombre": nombre,
            "rol": "AGENTE"
        }

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()
# -----------------------------------------
# REGISTRAR CONTACTO DE UNA OPORTUNIDAD
# -----------------------------------------

@app.post("/registrar_contacto")
def registrar_contacto_endpoint(
    data: dict = Body(...),
    credenciales: HTTPAuthorizationCredentials = Depends(seguridad_comercial)
):

    # Validar autenticacion
    if credenciales is None:
        raise HTTPException(
            status_code=401,
            detail="Token no proporcionado"
        )

    # Identificar al agente autenticado
    usuario = verificar_token(
        authorization=f"Bearer {credenciales.credentials}"
    )

    # Registrar contacto
    try:
        return matches.registrar_contacto(
            id_match=data["id_match"],
            agente=usuario["usuario"],
            interlocutor=data["interlocutor"],
            medio=data["medio"],
            resultado=data["resultado"],
            resumen=data["resumen"],
            proxima_accion=data.get("proxima_accion"),
            fecha_proxima_accion=data.get("fecha_proxima_accion")
        )

    except ValueError as e:
        raise HTTPException(
            status_code=403,
            detail=str(e)
        )
# -----------------------------------------
# CONSULTAR HISTORIAL DE CONTACTOS
# -----------------------------------------

@app.get("/historial_contactos")
def historial_contactos_endpoint(
    id_match: int,
    credenciales: HTTPAuthorizationCredentials = Depends(seguridad_comercial)
):

    # Verificar autenticacion
    if credenciales is None:
        raise HTTPException(
            status_code=401,
            detail="Token no proporcionado"
        )

    # Validar token JWT
    verificar_token(
        authorization=f"Bearer {credenciales.credentials}"
    )

    # Consultar historial
    return matches.consultar_historial_contactos(
        id_match=id_match
    )
# -----------------------------------------
# CAMBIAR ESTADO COMERCIAL
# -----------------------------------------

@app.post("/cambiar_estado_comercial")
def cambiar_estado_comercial_endpoint(
    data: dict = Body(...),
    credenciales: HTTPAuthorizationCredentials = Depends(seguridad_comercial)
):

    # Verificar autenticacion
    if credenciales is None:
        raise HTTPException(
            status_code=401,
            detail="Token no proporcionado"
        )

    # Validar token JWT
    verificar_token(
        authorization=f"Bearer {credenciales.credentials}"
    )

    # Cambiar estado comercial
    try:
        return matches.cambiar_estado_comercial(
            id_match=data["id_match"],
            nuevo_estado=data["nuevo_estado"]
        )

    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail=str(e)
        )
@app.get("/evaluar_duplicado_comercial")
def evaluar_duplicado_comercial_endpoint(
    id_oportunidad_1: int,
    id_oportunidad_2: int
):
    conn = get_conn()

    try:
        return evaluar_duplicado_comercial(
            conn,
            id_oportunidad_1,
            id_oportunidad_2
        )
    finally:
        conn.close()
@app.post("/registrar_duplicado_comercial")
def registrar_duplicado_comercial_endpoint(
    id_oportunidad_1: int,
    id_oportunidad_2: int
):
    conn = get_conn()

    try:
        return registrar_duplicado_comercial(
            conn,
            id_oportunidad_1,
            id_oportunidad_2
        )
    finally:
        conn.close()
@app.get("/verificar_bloqueo_duplicado")
def verificar_bloqueo_duplicado_endpoint(
    id_match: int,
    agente: str
):
    conn = get_conn()

    try:
        return verificar_bloqueo_duplicado(
            conn,
            id_match,
            agente
        )
    finally:
        conn.close()
# -----------------------------------------
# REPORTAR POSIBLE DUPLICADO MANUALMENTE
# -----------------------------------------

@app.post("/reportar_duplicado_manual")
def reportar_duplicado_manual_endpoint(
    data: dict = Body(...),
    credenciales: HTTPAuthorizationCredentials = Depends(seguridad_comercial)
):

    # Validar autenticacion
    if credenciales is None:
        raise HTTPException(
            status_code=401,
            detail="Token no proporcionado"
        )

    # Identificar al agente desde el JWT
    usuario = verificar_token(
        authorization=f"Bearer {credenciales.credentials}"
    )

    conn = get_conn()

    try:
        return reportar_duplicado_manual(
            conn=conn,
            id_oportunidad_1=data["id_oportunidad_1"],
            id_oportunidad_2=data["id_oportunidad_2"],
            agente=usuario["usuario"],
            motivo=data["motivo"],
            evidencias=data.get("evidencias")
        )

    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail=str(e)
        )

    finally:
        conn.close()
# -----------------------------------------
# VALIDAR REPORTE MANUAL DE DUPLICADO
# -----------------------------------------

@app.get("/validar_reporte_duplicado_manual")
def validar_reporte_duplicado_manual_endpoint(
    id_reporte: int,
    credenciales: HTTPAuthorizationCredentials = Depends(seguridad_comercial)
):

    # Validar autenticacion
    if credenciales is None:
        raise HTTPException(
            status_code=401,
            detail="Token no proporcionado"
        )

    # Verificar JWT
    usuario = verificar_token(
        authorization=f"Bearer {credenciales.credentials}"
    )

    conn = get_conn()

    try:
        return validar_reporte_duplicado_manual(
            conn,
            id_reporte
        )

    finally:
        conn.close()
# -----------------------------------------
# VERIFICAR EVIDENCIAS DE REPORTE MANUAL
# -----------------------------------------

@app.get("/verificar_evidencias_reporte_manual")
def verificar_evidencias_reporte_manual_endpoint(
    id_reporte: int,
    credenciales: HTTPAuthorizationCredentials = Depends(seguridad_comercial)
):

    if credenciales is None:
        raise HTTPException(
            status_code=401,
            detail="Token no proporcionado"
        )

    usuario = verificar_token(
        authorization=f"Bearer {credenciales.credentials}"
    )

    conn = get_conn()

    try:
        return verificar_evidencias_reporte_manual(
            conn,
            id_reporte
        )

    finally:
        conn.close()
def evaluar_compatibilidad_duplicado(tipo_1, tipo_2):
    tipo_1 = (tipo_1 or "").strip().upper()
    tipo_2 = (tipo_2 or "").strip().upper()

    tipos_validos = {"BUSCO", "VENDO"}

    if tipo_1 not in tipos_validos or tipo_2 not in tipos_validos:
        return {
            "compatible": None,
            "motivo": "TIPO_INDETERMINADO"
        }

    if tipo_1 != tipo_2:
        return {
            "compatible": False,
            "motivo": "TIPOS_INCOMPATIBLES"
        }

    return {
        "compatible": True,
        "motivo": "CONTINUAR_EVALUACION"
    }
@app.get("/gerente/reportes-duplicados-pendientes")
def obtener_reportes_pendientes_gerente(
    credenciales: HTTPAuthorizationCredentials = Depends(seguridad_registro)
):
    # 1. Comprobar que se recibió un token
    if credenciales is None:
        raise HTTPException(
            status_code=401,
            detail="Token requerido"
        )

    # 2. Comprobar configuración JWT
    jwt_secret = os.getenv("JWT_SECRET")

    if not jwt_secret:
        raise HTTPException(
            status_code=503,
            detail="Autenticación no configurada"
        )

    # 3. Validar token e identificar usuario
    try:
        payload = jwt.decode(
            credenciales.credentials,
            jwt_secret,
            algorithms=["HS256"],
            options={"require": ["sub", "exp"]}
        )

        id_usuario = int(payload["sub"])

    except (jwt.InvalidTokenError, ValueError, TypeError, KeyError):
        raise HTTPException(
            status_code=401,
            detail="Token inválido o vencido"
        )

    # 4. Consultar permisos actuales del usuario
    conn = get_conn()

    try:
        cur = conn.cursor()

        try:
            cur.execute("""
                SELECT rol, activo
                FROM usuarios_autorizados
                WHERE id = %s
            """, (id_usuario,))

            usuario = cur.fetchone()

        finally:
            cur.close()

        # 5. Verificar usuario activo
        if not usuario or not usuario[1]:
            raise HTTPException(
                status_code=403,
                detail="Usuario no autorizado"
            )

        rol = usuario[0]

        # 6. Permitir únicamente al administrador
        if rol != "ADMIN":
            raise HTTPException(
                status_code=403,
                detail="Acceso exclusivo del gerente"
            )

        # 7. Obtener reportes pendientes
        resultado = listar_reportes_pendientes_gerente(conn)

        return resultado

    finally:
        conn.close()
@app.get("/gerente/reportes/{id_reporte}/expediente")
def consultar_expediente_gerente(
    id_reporte: int,
    credenciales: HTTPAuthorizationCredentials = Depends(seguridad_registro)
):
    """
    Consulta el expediente de un reporte manual.

    Acceso exclusivo ADMIN.
    SOLO LECTURA.
    """

    # 1. Comprobar token
    if credenciales is None:
        raise HTTPException(
            status_code=401,
            detail="Token requerido"
        )

    # 2. Comprobar configuracion JWT
    jwt_secret = os.getenv("JWT_SECRET")

    if not jwt_secret:
        raise HTTPException(
            status_code=503,
            detail="Autenticación no configurada"
        )

    # 3. Validar token
    try:
        payload = jwt.decode(
            credenciales.credentials,
            jwt_secret,
            algorithms=["HS256"],
            options={"require": ["sub", "exp"]}
        )

        id_usuario = int(payload["sub"])

    except (jwt.InvalidTokenError, ValueError, TypeError, KeyError):
        raise HTTPException(
            status_code=401,
            detail="Token inválido o vencido"
        )

    # 4. Abrir conexion
    conn = get_conn()

    try:
        cur = conn.cursor()

        try:
            cur.execute("""
                SELECT rol, activo
                FROM usuarios_autorizados
                WHERE id = %s
            """, (id_usuario,))

            usuario = cur.fetchone()

        finally:
            cur.close()

        # 5. Verificar usuario activo
        if not usuario or not usuario[1]:
            raise HTTPException(
                status_code=403,
                detail="Usuario no autorizado"
            )

        # 6. Verificar rol ADMIN
        rol = usuario[0]

        if rol != "ADMIN":
            raise HTTPException(
                status_code=403,
                detail="Acceso exclusivo del gerente"
            )

        # 7. Consultar expediente
        resultado = obtener_expediente_gerente(
            conn,
            id_reporte
        )

        if not resultado.get("ok"):
            raise HTTPException(
                status_code=404,
                detail="El reporte solicitado no existe"
            )

        return resultado

    finally:
        conn.close()
# ===========DECSION GERENTE=================
@app.post("/gerente/duplicados/{id_reporte}/decision")
def registrar_decision_gerente_endpoint(
    id_reporte: int,
    datos: DecisionGerenteRequest,
    credenciales: HTTPAuthorizationCredentials = Depends(seguridad_registro)
):
    """
    Registra la decisión del administrador sobre un reporte.

    Acceso exclusivo ADMIN.
    No modifica reservas ni gestiones comerciales.
    """

    # 1. Comprobar token
    if credenciales is None:
        raise HTTPException(
            status_code=401,
            detail="Token requerido"
        )

    # 2. Comprobar configuración JWT
    jwt_secret = os.getenv("JWT_SECRET")

    if not jwt_secret:
        raise HTTPException(
            status_code=503,
            detail="Autenticación no configurada"
        )

    # 3. Validar token
    try:
        payload = jwt.decode(
            credenciales.credentials,
            jwt_secret,
            algorithms=["HS256"],
            options={"require": ["sub", "exp"]}
        )

        id_usuario = int(payload["sub"])

    except (jwt.InvalidTokenError, ValueError, TypeError, KeyError):
        raise HTTPException(
            status_code=401,
            detail="Token inválido o vencido"
        )

    # 4. Consultar usuario autorizado
    conn = get_conn()

    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT rol, activo, usuario
                FROM usuarios_autorizados
                WHERE id = %s
            """, (id_usuario,))

            usuario = cur.fetchone()

    finally:
        conn.close()

    # 5. Verificar usuario activo
    if not usuario or not usuario[1]:
        raise HTTPException(
            status_code=403,
            detail="Usuario no autorizado"
        )

    # 6. Verificar rol ADMIN
    if usuario[0] != "ADMIN":
        raise HTTPException(
            status_code=403,
            detail="Acceso exclusivo del gerente"
        )

    # 7. Identificar administrador
    revisado_por = usuario[2]

    # 8. Registrar decisión
    try:
        resultado = registrar_decision_gerente(
            id_reporte=id_reporte,
            decision=datos.decision,
            motivo_decision=datos.motivo_decision,
            revisado_por=revisado_por
        )

        return resultado

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        )
