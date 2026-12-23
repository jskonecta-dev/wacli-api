import psycopg2
import os
import re


def guardar_oportunidad(cur, dato):

    cur.execute("""
        INSERT INTO oportunidades
        (
            message_id,
            tipo,
            tipo_inmueble,
            ciudad,
            habitaciones,
            monto,
            descripcion
        )
        VALUES (%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT DO NOTHING
    """,
    (
        dato["message_id"],
        dato["tipo"],
        dato["tipo_inmueble"],
        dato["ciudad"],
        dato["habitaciones"],
        dato["monto"],
        dato["texto"]
    ))





def ejecutar_analizador():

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
            message_id,
            text
        FROM messages
        WHERE chat_name IN (
            SELECT nombre_chat
            FROM chats_inmobiliarios
        )
        AND ts >= EXTRACT(
            EPOCH FROM NOW() - INTERVAL '12 months'
        )
        AND (
            text ~* '\\mbusco\\M'
            OR text ~* '\\mcompro\\M'
            OR text ~* '\\mvendo\\M'
            OR text ~* '\\malquilo\\M'
        )
        ORDER BY ts DESC, message_id DESC
        LIMIT 20
    """)
   
    mensajes = cur.fetchall()

    resultado = []

    for msg in mensajes:

        texto = (msg[1] or "").lower()

        tipo = None

        if re.search(r'\bvendo\b', texto):
            tipo = "VENDO"

        elif re.search(r'\bbusco\b', texto):
            tipo = "BUSCO"

        elif re.search(r'\balquilo\b', texto):
            tipo = "ALQUILO"

        elif re.search(r'\bcompro\b', texto):
            tipo = "COMPRO"

        ciudad = None

        for c in [
            "doral",
            "weston",
            "miami",
            "hialeah",
            "kendall",
            "coral gables"
        ]:
            if c in texto:
                ciudad = c.title()
                break

        habitaciones = None

        m = re.search(r'(\d+)\s*habitaciones?', texto)

        if m:
            habitaciones = int(m.group(1))

        monto = None

        m = re.search(r'(\d{5,7})', texto)

        if m:
            monto = int(m.group(1))

        tipo_inmueble = None

        if "apartamento" in texto:
            tipo_inmueble = "APARTAMENTO"

        elif "casa" in texto:
            tipo_inmueble = "CASA"

        elif "local" in texto:
            tipo_inmueble = "LOCAL"

        elif "terreno" in texto:
            tipo_inmueble = "TERRENO"

        elif "oficina" in texto:
            tipo_inmueble = "OFICINA"

        if tipo:

            resultado.append({
                "message_id": msg[0],
                "tipo": tipo,
                "tipo_inmueble": tipo_inmueble,
                "ciudad": ciudad,
                "habitaciones": habitaciones,
                "monto": monto,
                "texto": msg[1]
            })

    if len(resultado) > 0:

        for item in resultado:

            guardar_oportunidad(
                cur,
                item
            )
       

        conn.commit()

    cur.close()
    conn.close()

    return {
        "guardadas": len(resultado)
    }

def limpiar_chats_inmobiliarios():
    try:
        conn = psycopg2.connect(
            host=os.getenv("PGHOST"),
            database=os.getenv("PGDATABASE"),
            user=os.getenv("PGUSER"),
            password=os.getenv("PGPASSWORD"),
            port=os.getenv("PGPORT"),
            sslmode="require"
        )
        cur = conn.cursor()
        cur.execute("DELETE FROM chats_inmobiliarios")
        eliminados = cur.rowcount
        conn.commit()
        return {"ok": True, "eliminados": eliminados}
    except Exception as e:
        return {"ok": False, "error": str(e)}
    finally:
        conn.close()
