import psycopg2
import os
from math import radians, sin, cos, sqrt, atan2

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
# -----------------------------
# GEOCODIFICAR ZONAS
# -----------------------------
def geocodificar_zonas():

    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        SELECT
            z.id,
            z.nombre
        FROM zonas z
        WHERE z.latitud IS NULL
           OR z.longitud IS NULL
    """)

    zonas = cur.fetchall()

    actualizadas = 0

    for zona_id, nombre in zonas:
        print("BUSCANDO:", nombre)
        

        cur.execute("""
            SELECT
                latitud,
                longitud
            FROM zonas_referencia
            WHERE LOWER(nombre) = LOWER(%s)
        """,
        (nombre,))

        referencia = cur.fetchone()
        print("REFERENCIA:", referencia)

        if referencia:

            latitud = referencia[0]
            longitud = referencia[1]

            cur.execute("""
                UPDATE zonas
                SET
                    latitud = %s,
                    longitud = %s
                WHERE id = %s
            """,
            (
                latitud,
                longitud,
                zona_id
            ))

            actualizadas += 1

    conn.commit()

    cur.close()
    conn.close()

    return {
        "zonas_encontradas": len(zonas),
        "zonas_actualizadas": actualizadas
    }
# -----------------------------
# POBLAR ZONAS
# -----------------------------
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
    conn = get_conn()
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

def distancia_km(lat1, lon1, lat2, lon2):
    R = 6371.0

    lat1 = radians(lat1)
    lon1 = radians(lon1)
    lat2 = radians(lat2)
    lon2 = radians(lon2)

    dlat = lat2 - lat1
    dlon = lon2 - lon1

    a = (
        sin(dlat / 2) ** 2
        + cos(lat1)
        * cos(lat2)
        * sin(dlon / 2) ** 2
    )

    c = 2 * atan2(sqrt(a), sqrt(1 - a))

    return R * c




