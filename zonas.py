import psycopg2
import os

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


def poblar_zonas():
    conn = get_conn()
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

def actualizar_coordenadas_oportunidades():
    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        UPDATE oportunidades o
        SET
            latitud = z.latitud,
            longitud = z.longitud
        FROM zonas z
        WHERE o.zona = z.nombre
        AND (
            o.latitud IS NULL
            OR o.longitud IS NULL
        )
    """)

    actualizadas = cur.rowcount

    conn.commit()

    return {
        "oportunidades_actualizadas": actualizadas
    }
    




def geocodificar_zonas():
    conn = get_conn()
    cur = conn.cursor()

    coordenadas = {
        "Doral": (25.8195, -80.3553),
        "Weston": (26.1004, -80.3998)
    }

    actualizadas = 0

    for nombre, (lat, lon) in coordenadas.items():
        cur.execute("""
            UPDATE zonas
            SET latitud = %s,
                longitud = %s
            WHERE nombre = %s
        """, (lat, lon, nombre))

        actualizadas += cur.rowcount

    conn.commit()

    return {
        "zonas_actualizadas": actualizadas
    }






