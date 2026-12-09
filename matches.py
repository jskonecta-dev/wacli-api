import psycopg2
import os

def cerrar_match(
    id_match,
    tipo_cierre,
    monto_cierre
):

    conn = psycopg2.connect(
        host=os.getenv("PGHOST"),
        database=os.getenv("PGDATABASE"),
        user=os.getenv("PGUSER"),
        password=os.getenv("PGPASSWORD"),
        port=os.getenv("PGPORT"),
        sslmode="require"
    )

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
        "match_actualizado": filas
    }
