from db import get_connection

def generar_matches():

    conn = get_connection()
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
