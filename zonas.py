import psycopg2
import os
from math import radians, sin, cos, sqrt, atan2
import requests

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

    conn = get_conn()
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
# -----------------------
# consultar Nominatim para nuevas coordenadas
#------------------------
def actualizar_zonas_referencia():
    conn = get_conn()
    cur = conn.cursor()

    cur.execute("""
        SELECT
            id,
            nombre
        FROM zonas_referencia
        WHERE latitud IS NULL
           OR longitud IS NULL
    """)

    zonas = cur.fetchall()

    actualizadas = 0

    headers = {
        "User-Agent": "buscador-inmobiliario/1.0"
    }

    for zona_id, nombre in zonas:

        try:

            print("BUSCANDO:", nombre)

            respuesta = requests.get(
                "https://nominatim.openstreetmap.org/search",
                params={
                    "q": f"{nombre}, Caracas, Venezuela",
                    "format": "json",
                    "limit": 1
                },
                headers=headers,
                timeout=10
            )

            datos = respuesta.json()

            print("RESPUESTA:", datos)

            if len(datos) > 0:

                latitud = float(datos[0]["lat"])
                longitud = float(datos[0]["lon"])

                cur.execute("""
                    UPDATE zonas_referencia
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

                print(
                    "ACTUALIZADA:",
                    nombre,
                    latitud,
                    longitud
                )

            else:

                print(
                    "SIN RESULTADO:",
                    nombre
                )

        except Exception as e:

            print(
                "ERROR EN",
                nombre,
                str(e)
            )

    conn.commit()

    cur.close()
    conn.close()

    return {
        "zonas_actualizadas": actualizadas
    }



