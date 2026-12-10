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

def consultar_oportunidades():
    conn = get_connection()
    cur = conn.cursor()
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
    """,)
    filas = cur.fetchall()
    oportunidades = []
    for fila in filas:
        oportunidades.append({
            "id_match": fila[0],
            "nivel": fila[1],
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
