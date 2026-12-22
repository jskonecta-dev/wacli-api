import psycopg2
import os


def get_connection():
    return psycopg2.connect(
        host=os.getenv("PGHOST"),
        database=os.getenv("PGDATABASE"),
        user=os.getenv("PGUSER"),
        password=os.getenv("PGPASSWORD"),
        port=os.getenv("PGPORT"),
        sslmode="require"
    )
#--------------------------
# consultar_oportunidades con filtros
#--------------------------
def consultar_oportunidades(nivel=None):
    conn = get_connection()
    cur = conn.cursor()
    if nivel:
        cur.execute("""
            SELECT
                id,
                nivel,
                score,
                mensaje,
                busca_nombre,
                busca_grupo,
                ofrece_nombre,
                ofrece_grupo,
                tipo_inmueble,
                tipo_operacion
            FROM matches
            WHERE estado = 'NUEVA'
              AND nivel = %s
            ORDER BY score DESC;
        """, (nivel,))
    else:
        cur.execute("""
            SELECT
                id,
                nivel,
                score,
                mensaje,
                busca_nombre,
                busca_grupo,
                ofrece_nombre,
                ofrece_grupo,
                tipo_inmueble,
                tipo_operacion
            FROM matches
            WHERE estado = 'NUEVA'
            ORDER BY score DESC;
        """)
    filas = cur.fetchall()
    oportunidades = []
    for fila in filas:
        oportunidades.append({
            "id_match": fila[0],
            "nivel": fila[1],
            "score": fila[2],
            "mensaje": fila[3],
            "busca_nombre": fila[4],
            "busca_grupo": fila[5],
            "ofrece_nombre": fila[6],
            "ofrece_grupo": fila[7],
            "tipo_inmueble": fila[8],
            "tipo_operacion": fila[9]
        })
    cur.close()
    conn.close()
    return {
        "cantidad_oportunidades": len(oportunidades),
        "detalle_oportunidades": oportunidades
    }
def cerrar_match(
    id_match,
    tipo_cierre,
    monto_cierre
):
    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        UPDATE matches
        SET
            estado = 'CERRADA',
            cerrado = TRUE,
            fecha_cierre = NOW(),
            tipo_cierre = %s,
            monto_cierre = %s
        WHERE id = %s
    """,
    (
        tipo_cierre,
        monto_cierre,
        id_match
    ))

    conn.commit()

    filas = cur.rowcount

    cur.close()
    conn.close()

    return {
        "ok": filas > 0,
        "match_actualizado": filas
    }


def descartar_match(id_match):

    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        UPDATE matches
        SET estado = 'DESCARTADA'
        WHERE id = %s
    """,
    (
        id_match,
    ))

    conn.commit()

    filas = cur.rowcount

    cur.close()
    conn.close()

    return {
        "ok": filas > 0,
        "match_actualizado": filas,
        "mensaje": "Oportunidad descartada"
    }
# -----------------------------------------
# REGISTRAR CONTACTO DE UNA OPORTUNIDAD
# -----------------------------------------

def registrar_contacto(
    id_match,
    agente,
    interlocutor,
    medio,
    resultado,
    resumen,
    proxima_accion=None,
    fecha_proxima_accion=None
):

    conn = get_connection()

    try:
        cur = conn.cursor()

        # Verificar que existe la oportunidad
        cur.execute("""
            SELECT id
            FROM matches
            WHERE id = %s
        """, (id_match,))

        if not cur.fetchone():
            raise ValueError("El match no existe")

        # Registrar el contacto
        cur.execute("""
            INSERT INTO contactos_matches (
                id_match,
                agente,
                interlocutor,
                medio,
                resultado,
                resumen,
                proxima_accion,
                fecha_proxima_accion
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
        """, (
            id_match,
            agente,
            interlocutor,
            medio,
            resultado,
            resumen,
            proxima_accion,
            fecha_proxima_accion
        ))

        id_contacto = cur.fetchone()[0]

        conn.commit()

        return {
            "ok": True,
            "mensaje": "Contacto registrado correctamente",
            "id_contacto": id_contacto,
            "id_match": id_match,
            "agente": agente
        }

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()
# -----------------------------------------
# CONSULTAR HISTORIAL DE CONTACTOS
# -----------------------------------------

def consultar_historial_contactos(id_match):

    conn = get_connection()

    try:
        cur = conn.cursor()

        cur.execute("""
            SELECT
                id,
                id_match,

                fecha AT TIME ZONE 'UTC'
                      AT TIME ZONE 'America/New_York'
                      AS fecha_local,

                agente,
                interlocutor,
                medio,
                resultado,
                resumen,
                proxima_accion,

                fecha_proxima_accion AT TIME ZONE 'UTC'
                    AT TIME ZONE 'America/New_York'
                    AS fecha_proxima_accion

            FROM contactos_matches

            WHERE id_match = %s

            ORDER BY fecha DESC, id DESC

        """, (id_match,))

        filas = cur.fetchall()

        historial = []

        for fila in filas:

            historial.append({
                "id_contacto": fila[0],
                "id_match": fila[1],
                "fecha": fila[2].isoformat() if fila[2] else None,
                "agente": fila[3],
                "interlocutor": fila[4],
                "medio": fila[5],
                "resultado": fila[6],
                "resumen": fila[7],
                "proxima_accion": fila[8],
                "fecha_proxima_accion": (
                    fila[9].isoformat() if fila[9] else None
                )
            })

        return {
            "ok": True,
            "id_match": id_match,
            "total_contactos": len(historial),
            "historial": historial
        }

    finally:
        conn.close()
