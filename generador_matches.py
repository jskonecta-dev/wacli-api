import psycopg2
import os

def generar_matches():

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
        SELECT
            id,
            message_id,
            tipo,
            tipo_inmueble,
            ciudad,
            habitaciones,
            monto
        FROM oportunidades
    """)

    oportunidades = cur.fetchall()

    cur.close()
    conn.close()

    return {
        "cantidad": len(oportunidades),
        "oportunidades": oportunidades
    }
