import psycopg2
import os

def poblar_zonas():
    conn = get_connection()
    cur = conn.cursor()

    # Obtener zonas únicas de oportunidades
    cur.execute("""
        SELECT DISTINCT zona
        FROM oportunidades
        WHERE zona IS NOT NULL
          AND TRIM(zona) <> ''
    """)

    zonas = cur.fetchall()

    insertadas = 0

    for fila in zonas:
        nombre_zona = fila[0]

        cur.execute("""
            INSERT INTO zonas (nombre)
            VALUES (%s)
            ON CONFLICT (nombre) DO NOTHING
        """, (nombre_zona,))

        if cur.rowcount > 0:
            insertadas += 1

    conn.commit()

    return {
        "zonas_detectadas": len(zonas),
        "zonas_insertadas": insertadas
    }
