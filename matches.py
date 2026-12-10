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
            mensaje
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
            "mensaje": fila[3]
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
