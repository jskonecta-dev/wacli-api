import psycopg2
import os
from duplicados import verificar_bloqueo_duplicado


def get_connection():
    return psycopg2.connect(
        host=os.getenv("PGHOST"),
        database=os.getenv("PGDATABASE"),
        user=os.getenv("PGUSER"),
        password=os.getenv("PGPASSWORD"),
        port=os.getenv("PGPORT"),
        sslmode="require"
    )
#--------------------------
# consultar_oportunidades con filtros
#--------------------------
def consultar_oportunidades(nivel=None):
    conn = get_connection()

    try:
        cur = conn.cursor()

        try:
            consulta = """
                SELECT
                    m.id,
                    m.nivel,
                    m.score,
                    m.mensaje,
                    m.busca_nombre,
                    m.busca_grupo,
                    m.ofrece_nombre,
                    m.ofrece_grupo,
                    m.tipo_inmueble,
                    m.tipo_operacion
                FROM matches m

                JOIN oportunidades oa
                    ON oa.id = m.oportunidad_a

                JOIN oportunidades ob
                    ON ob.id = m.oportunidad_b

                WHERE m.estado = 'NUEVA'

                  AND oa.activa_comercialmente = TRUE

                  AND ob.activa_comercialmente = TRUE
            """

            parametros = []

            if nivel:
                consulta += " AND m.nivel = %s"
                parametros.append(nivel)

            consulta += " ORDER BY m.score DESC"

            cur.execute(consulta, tuple(parametros))

            filas = cur.fetchall()

        finally:
            cur.close()

    finally:
        conn.close()

    oportunidades = []

    for fila in filas:
        oportunidades.append({
            "id_match": fila[0],
            "nivel": fila[1],
            "score": fila[2],
            "mensaje": fila[3],
            "busca_nombre": fila[4],
            "busca_grupo": fila[5],
            "ofrece_nombre": fila[6],
            "ofrece_grupo": fila[7],
            "tipo_inmueble": fila[8],
            "tipo_operacion": fila[9]
        })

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
# -----------------------------------------
# REGISTRAR CONTACTO DE UNA OPORTUNIDAD
# CON RESERVA AUTOMATICA
# -----------------------------------------

def registrar_contacto(
    id_match,
    agente,
    interlocutor,
    medio,
    resultado,
    resumen,
    proxima_accion=None,
    fecha_proxima_accion=None
):

    conn = get_connection()

    try:
        cur = conn.cursor()

        # 1. Obtener configuracion de reservas
        cur.execute("""
            SELECT dias_reserva
            FROM configuracion_crm
            ORDER BY id
            LIMIT 1
        """)

        configuracion = cur.fetchone()

        if not configuracion:
            raise ValueError("No existe configuracion CRM")

        dias_reserva = configuracion[0]

        # 2. Bloqueo transaccional del match
        cur.execute("""
            SELECT
                m.estado,
                g.usuario,
                g.fecha_vencimiento_reserva
            FROM matches m
            JOIN gestion_matches g
                ON g.id_match = m.id
            WHERE m.id = %s
            FOR UPDATE OF g
        """, (id_match,))

        oportunidad = cur.fetchone()

        if not oportunidad:
            raise ValueError(
                "La oportunidad no existe o no tiene registro de gestion"
            )

        estado, responsable, vencimiento = oportunidad

        # 3. Comprobar estado comercial
        if estado != "NUEVA":
            raise ValueError(
                "No se pueden registrar contactos en esta oportunidad"
            )

        # 4. Consultar hora actual
        cur.execute("SELECT LOCALTIMESTAMP")
        ahora = cur.fetchone()[0]

        # 5. Verificar colaboracion aprobada
        cur.execute("""
            SELECT 1
            FROM colaboraciones_matches
            WHERE id_match = %s
              AND estado = 'APROBADA'
              AND agente_principal = %s
              AND agente_colaborador = %s
            LIMIT 1
        """, (
            id_match,
            responsable,
            agente
        ))

        colaborador_autorizado = False

        # 6. Comprobar reserva existente
        if responsable is not None:

            if vencimiento is None or vencimiento <= ahora:
                raise ValueError(
                    "La reserva ha vencido. Pendiente de reasignacion"
                )

            if agente != responsable and not colaborador_autorizado:
                raise ValueError(
                    "Esta oportunidad esta reservada por otro agente"
                )

        # 7. Verificar proteccion comercial por duplicados
        proteccion = verificar_bloqueo_duplicado(
            conn,
            id_match,
            agente
        )

        if not proteccion["ok"]:
            raise ValueError(
                proteccion["mensaje"]
            )

        if not proteccion["permitido"]:
            raise ValueError(
                proteccion["mensaje"]
            )

        # 8. Calcular vencimiento de reserva
        cur.execute("""
            SELECT
                LOCALTIMESTAMP + (%s * INTERVAL '1 day')
        """, (dias_reserva,))

        nuevo_vencimiento = cur.fetchone()[0]

        # 9. Registrar contacto
        cur.execute("""
            INSERT INTO contactos_matches (
                id_match,
                agente,
                interlocutor,
                medio,
                resultado,
                resumen,
                proxima_accion,
                fecha_proxima_accion
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
        """, (
            id_match,
            agente,
            interlocutor,
            medio,
            resultado,
            resumen,
            proxima_accion,
            fecha_proxima_accion
        ))

        id_contacto = cur.fetchone()[0]

        # 10. Asignar o renovar reserva
        cur.execute("""
            UPDATE gestion_matches
            SET
                usuario = %s,
                fecha_asignacion = COALESCE(
                    fecha_asignacion,
                    %s
                ),
                fecha_contacto = %s,
                ultima_accion = %s,
                ultima_actualizacion = %s,
                fecha_vencimiento_reserva = %s
            WHERE id_match = %s
        """, (
            responsable if responsable is not None else agente,
            ahora,
            ahora,
            ahora,
            ahora,
            nuevo_vencimiento,
            id_match
        ))

        # 11. Confirmar transaccion
        conn.commit()

        return {
            "ok": True,
            "mensaje": "Contacto registrado correctamente",
            "id_contacto": id_contacto,
            "id_match": id_match,
            "agente": agente,
            "responsable": responsable if responsable is not None else agente,
            "fecha_vencimiento_reserva": str(nuevo_vencimiento)
        }

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()
# -----------------------------------------
# CONSULTAR HISTORIAL DE CONTACTOS
# -----------------------------------------

def consultar_historial_contactos(id_match):

    conn = get_connection()

    try:
        cur = conn.cursor()

        cur.execute("""
            SELECT
                id,
                id_match,

                fecha AT TIME ZONE 'UTC'
                      AT TIME ZONE 'America/New_York'
                      AS fecha_local,

                agente,
                interlocutor,
                medio,
                resultado,
                resumen,
                proxima_accion,

                fecha_proxima_accion AT TIME ZONE 'UTC'
                    AT TIME ZONE 'America/New_York'
                    AS fecha_proxima_accion

            FROM contactos_matches

            WHERE id_match = %s

            ORDER BY fecha DESC, id DESC

        """, (id_match,))

        filas = cur.fetchall()

        historial = []

        for fila in filas:

            historial.append({
                "id_contacto": fila[0],
                "id_match": fila[1],
                "fecha": fila[2].isoformat() if fila[2] else None,
                "agente": fila[3],
                "interlocutor": fila[4],
                "medio": fila[5],
                "resultado": fila[6],
                "resumen": fila[7],
                "proxima_accion": fila[8],
                "fecha_proxima_accion": (
                    fila[9].isoformat() if fila[9] else None
                )
            })

        return {
            "ok": True,
            "id_match": id_match,
            "total_contactos": len(historial),
            "historial": historial
        }

    finally:
        conn.close()
# -----------------------------------------
# CAMBIAR ESTADO COMERCIAL DE UNA OPORTUNIDAD
# -----------------------------------------

def cambiar_estado_comercial(id_match, nuevo_estado):

    estados_permitidos = [
        "NUEVA",
        "PENDIENTE",
        "CONTACTADA",
        "EN_NEGOCIACION"
    ]

    nuevo_estado = nuevo_estado.strip().upper()

    if nuevo_estado not in estados_permitidos:
        raise ValueError("Estado comercial no permitido")

    conn = get_connection()

    try:
        cur = conn.cursor()

        # Consultar y bloquear la oportunidad
        cur.execute("""
            SELECT estado, cerrado
            FROM matches
            WHERE id = %s
            FOR UPDATE
        """, (id_match,))

        fila = cur.fetchone()

        if not fila:
            raise ValueError("La oportunidad no existe")

        estado_actual, cerrado = fila

        # Proteger oportunidades finalizadas
        if estado_actual in ("CERRADA", "DESCARTADA") or cerrado:
            raise ValueError(
                "No se puede modificar una oportunidad finalizada"
            )

        # Actualizar estado comercial
        cur.execute("""
            UPDATE matches
            SET estado = %s
            WHERE id = %s
        """, (nuevo_estado, id_match))

        conn.commit()

        return {
            "ok": True,
            "id_match": id_match,
            "estado_anterior": estado_actual,
            "estado_nuevo": nuevo_estado,
            "mensaje": "Estado comercial actualizado correctamente"
        }

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()
