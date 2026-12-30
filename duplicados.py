from difflib import SequenceMatcher
from decimal import Decimal
import os
import psycopg2

def normalizar(valor):
    if valor is None:
        return ""
    return " ".join(str(valor).lower().split())
def similitud(texto1, texto2):
    a = normalizar(texto1)
    b = normalizar(texto2)
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()
def consultar_duplicados(conn, umbral=0.85):
    """
    Consulta oportunidades posiblemente duplicadas.
    No modifica registros.
    """
    if not 0 <= umbral <= 1:
        raise ValueError("El umbral debe estar entre 0 y 1")
    cur = conn.cursor()
    try:
        cur.execute("""
            SELECT
                id,
                tipo,
                descripcion,
                ubicacion,
                monto,
                sender_name
            FROM oportunidades
            WHERE activa_comercialmente = TRUE
            ORDER BY id
        """)
        oportunidades = cur.fetchall()
    finally:
        cur.close()
    duplicados = []
    for i, primera in enumerate(oportunidades):
        for segunda in oportunidades[i + 1:]:
            id1, tipo1, desc1, zona1, monto1, persona1 = primera
            id2, tipo2, desc2, zona2, monto2, persona2 = segunda
            if normalizar(tipo1) != normalizar(tipo2):
                continue
            if not zona1 or not zona2:
                continue
            if normalizar(zona1) != normalizar(zona2):
                continue
            if monto1 is not None and monto2 is not None:
                if Decimal(str(monto1)) != Decimal(str(monto2)):
                    continue
            puntuacion = similitud(desc1, desc2)
            if puntuacion < umbral:
                continue
            duplicados.append({
                "id_oportunidad_1": id1,
                "id_oportunidad_2": id2,
                "tipo": tipo1,
                "ubicacion": zona1,
                "similitud": round(puntuacion * 100, 2),
                "descripcion_1": desc1,
                "descripcion_2": desc2,
                "remitente_1": persona1,
                "remitente_2": persona2
            })
    return {
        "ok": True,
        "total_posibles_duplicados": len(duplicados),
        "duplicados": duplicados
    }
def consultar_proteccion_comercial(conn, id_oportunidad):
    """
    Consulta los matches y contactos relacionados
    con una oportunidad inmobiliaria.
    No modifica registros ni asignaciones.
    """
    cur = conn.cursor()
    try:
        cur.execute("""
            SELECT
                m.id AS id_match,
                m.estado AS estado_match,
                gm.usuario AS agente_responsable,
                gm.fecha_asignacion,
                gm.fecha_vencimiento_reserva,
                c.agente AS agente_contacto,
                MIN(c.fecha) AS primer_contacto,
                COUNT(c.id) AS total_contactos
            FROM matches m
            LEFT JOIN gestion_matches gm
                ON gm.id_match = m.id
            LEFT JOIN contactos_matches c
                ON c.id_match = m.id
            WHERE
                m.oportunidad_a = %s
                OR m.oportunidad_b = %s
            GROUP BY
                m.id,
                m.estado,
                gm.usuario,
                gm.fecha_asignacion,
                gm.fecha_vencimiento_reserva,
                c.agente
            ORDER BY
                primer_contacto ASC NULLS LAST,
                m.id
        """, (id_oportunidad, id_oportunidad))
        filas = cur.fetchall()
        resultados = []
        for fila in filas:
            resultados.append({
                "id_match": fila[0],
                "estado_match": fila[1],
                "agente_responsable": fila[2],
                "fecha_asignacion": (
                    str(fila[3]) if fila[3] else None
                ),
                "fecha_vencimiento_reserva": (
                    str(fila[4]) if fila[4] else None
                ),
                "agente_contacto": fila[5],
                "primer_contacto": (
                    str(fila[6]) if fila[6] else None
                ),
                "total_contactos": fila[7]
            })
        return {
            "ok": True,
            "id_oportunidad": id_oportunidad,
            "total_registros": len(resultados),
            "gestiones": resultados
        }
    finally:
        cur.close()
def evaluar_duplicado_comercial(conn, id_oportunidad_1, id_oportunidad_2):
    """
    Evalúa la prioridad comercial entre dos oportunidades
    posiblemente duplicadas.
    No modifica registros ni asignaciones.
    """
    if id_oportunidad_1 == id_oportunidad_2:
        raise ValueError("Las oportunidades deben ser diferentes")
    # -------------------------------------------------------
    # Validar duplicados antes de evaluar prioridad comercial
    # ------------------------------------------------------
    validacion = validar_duplicado(
        conn,
        id_oportunidad_1,
        id_oportunidad_2
    )
    if not validacion["ok"]:
        return validacion
    if not validacion["posible_duplicado"]:
        return {
            "ok": True,
            "id_oportunidad_1": id_oportunidad_1,
            "id_oportunidad_2": id_oportunidad_2,
            "estado": "NO_DUPLICADO",
            "estado_duplicidad": "NO_DUPLICADO",
            "estado_comercial": "NO_APLICA",
            "similitud": validacion["similitud"],
            "agente_prioritario": None,
            "mensaje": (
                "Las oportunidades no cumplen los criterios de duplicidad. No se aplica prioridad comercial."
            ),
            "razones": validacion["razones"]
        }
    proteccion_1 = consultar_proteccion_comercial(conn, id_oportunidad_1)
    proteccion_2 = consultar_proteccion_comercial(conn, id_oportunidad_2)
    def obtener_contactos(proteccion):
        contactos = []
        for gestion in proteccion["gestiones"]:
            if (
                gestion["agente_contacto"]
                and gestion["primer_contacto"]
            ):
                contactos.append({
                    "agente": gestion["agente_contacto"],
                    "fecha": gestion["primer_contacto"],
                    "id_match": gestion["id_match"]
                })
        return contactos
    contactos_1 = obtener_contactos(proteccion_1)
    contactos_2 = obtener_contactos(proteccion_2)
    todos_contactos = contactos_1 + contactos_2
    if not todos_contactos:
        return {
            "ok": True,
            "id_oportunidad_1": id_oportunidad_1,
            "id_oportunidad_2": id_oportunidad_2,
            "estado": "SIN_CONTACTOS",
            "estado_duplicidad": "POSIBLE_DUPLICADO",
            "estado_comercial": "SIN_CONTACTOS",
            "agente_prioritario": None,
            "requiere_revision": True,
            "mensaje": (
                "No existen contactos registrados. "
                "Se requiere revisión antes de asignar."
            )
        }
    todos_contactos.sort(key=lambda x: x["fecha"])
    primer_contacto = todos_contactos[0]
    agentes = {
        contacto["agente"]
        for contacto in todos_contactos
    }
    conflicto = len(agentes) > 1
    return {
        "ok": True,
        "id_oportunidad_1": id_oportunidad_1,
        "id_oportunidad_2": id_oportunidad_2,
        "estado": (
            "CONFLICTO_COMERCIAL"
            if conflicto
            else "PRIORIDAD_IDENTIFICADA"
        ),
        "estado_duplicidad": "POSIBLE_DUPLICADO",
        "estado_comercial": (
            "CONFLICTO_COMERCIAL"
            if conflicto
            else "PRIORIDAD_IDENTIFICADA"
        ),
        "agente_prioritario": primer_contacto["agente"],
        "fecha_primer_contacto": primer_contacto["fecha"],
        "id_match_origen": primer_contacto["id_match"],
        "requiere_revision": conflicto,
        "agentes_involucrados": sorted(agentes),
        "mensaje": (
            "Existen gestiones de diferentes agentes. "
            "Se requiere revisión del gerente."
            if conflicto
            else
            "Se identificó al agente con prioridad comercial."
        )
    }
# ----------------------------------------------
# validar con coordenadas exactas
# ----------------------------------------------
def validar_duplicado(
    conn,
    id_oportunidad_1,
    id_oportunidad_2,
    umbral=0.85
):
    """
    Comprueba si dos oportunidades son posibles duplicados.
    Requiere coordenadas exactamente iguales.
    No modifica registros ni asignaciones.
    """
    if id_oportunidad_1 == id_oportunidad_2:
        raise ValueError(
            "Las oportunidades deben ser diferentes"
        )
    if not 0 <= umbral <= 1:
        raise ValueError(
            "El umbral debe estar entre 0 y 1"
        )
    cur = conn.cursor()
    try:
        cur.execute("""
            SELECT
                id,
                tipo,
                descripcion,
                latitud,
                longitud,
                tipo_inmueble,
                habitaciones,
                monto
            FROM oportunidades
            WHERE id IN (%s, %s)
        """, (
            id_oportunidad_1,
            id_oportunidad_2
        ))
        filas = cur.fetchall()
    finally:
        cur.close()
    if len(filas) != 2:
        return {
            "ok": False,
            "estado": "OPORTUNIDAD_NO_ENCONTRADA",
            "mensaje": "No se encontraron ambas oportunidades."
        }
    oportunidades = {
        fila[0]: fila
        for fila in filas
    }
    primera = oportunidades[id_oportunidad_1]
    segunda = oportunidades[id_oportunidad_2]
    (
        _, tipo1, desc1, lat1, lon1,
        inmueble1, habitaciones1, monto1
    ) = primera

    (
        _, tipo2, desc2, lat2, lon2,
        inmueble2, habitaciones2, monto2
    ) = segunda
    razones = []
    # 1. Tipo de operación
    if normalizar(tipo1) != normalizar(tipo2):
        razones.append(
            "Las oportunidades tienen tipos de operación diferentes."
        )
    # 2. Coordenadas obligatorias y exactamente iguales
    if (
        lat1 is None
        or lon1 is None
        or lat2 is None
        or lon2 is None
    ):
        razones.append(
            "Una o ambas oportunidades no tienen coordenadas completas."
        )
    elif (
        Decimal(str(lat1)) != Decimal(str(lat2))
        or Decimal(str(lon1)) != Decimal(str(lon2))
    ):
        razones.append(
            "Las coordenadas geográficas son diferentes."
        )
    # 3. Tipo de inmueble
    if inmueble1 and inmueble2:
        if normalizar(inmueble1) != normalizar(inmueble2):
            razones.append(
                "Los tipos de inmueble son diferentes."
            )
    # 4. Habitaciones
    if habitaciones1 is not None and habitaciones2 is not None:
        if habitaciones1 != habitaciones2:
            razones.append(
                "La cantidad de habitaciones es diferente."
            )
    # 5. Similitud de descripciones
    puntuacion = similitud(desc1, desc2)
    if puntuacion < umbral:
        razones.append(
            "Las descripciones no alcanzan el umbral de similitud."
        )
    # 6. Precio informativo, no excluyente
    diferencia_monto = False
    if monto1 is not None and monto2 is not None:
        diferencia_monto = (
            Decimal(str(monto1)) != Decimal(str(monto2))
        )
    posible_duplicado = len(razones) == 0
    return {
        "ok": True,
        "id_oportunidad_1": id_oportunidad_1,
        "id_oportunidad_2": id_oportunidad_2,
        "posible_duplicado": posible_duplicado,
        "similitud": round(puntuacion * 100, 2),
        "umbral": umbral * 100,
        "coordenadas_iguales": (
            lat1 is not None
            and lon1 is not None
            and lat2 is not None
            and lon2 is not None
            and Decimal(str(lat1)) == Decimal(str(lat2))
            and Decimal(str(lon1)) == Decimal(str(lon2))
        ),
        "diferencia_monto": diferencia_monto,
        "estado": (
            "POSIBLE_DUPLICADO"
            if posible_duplicado
            else "NO_DUPLICADO"
        ),
        "razones": razones,
        "mensaje": (
            "Las oportunidades presentan características compatibles "
            "con un posible duplicado."
            if posible_duplicado
            else
            "Las oportunidades no cumplen los criterios "
            "establecidos para considerarse duplicadas."
        )
    }
def registrar_duplicado_comercial(
    conn,
    id_oportunidad_1,
    id_oportunidad_2
):
    """
    Registra un posible duplicado comercial.

    Guarda agentes y fechas de primeros contactos.
    Actualiza los datos comerciales de casos pendientes
    previamente registrados.

    No modifica matches, contactos ni reservas.
    """

    # Ordenar identificadores
    id1 = min(id_oportunidad_1, id_oportunidad_2)
    id2 = max(id_oportunidad_1, id_oportunidad_2)

    # Evaluar duplicidad y prioridad comercial
    evaluacion = evaluar_duplicado_comercial(
        conn,
        id1,
        id2
    )

    if not evaluacion["ok"]:
        return evaluacion

    if evaluacion["estado_duplicidad"] != "POSIBLE_DUPLICADO":
        return {
            "ok": True,
            "registrado": False,
            "estado": "NO_DUPLICADO",
            "mensaje": (
                "Las oportunidades no cumplen los criterios "
                "de duplicidad. No se registra el caso."
            )
        }

    validacion = validar_duplicado(conn, id1, id2)

    # Consultar gestiones de ambas oportunidades
    proteccion_1 = consultar_proteccion_comercial(conn, id1)
    proteccion_2 = consultar_proteccion_comercial(conn, id2)

    def obtener_primer_contacto(proteccion):
        contactos = []

        for gestion in proteccion["gestiones"]:
            if (
                gestion["agente_contacto"]
                and gestion["primer_contacto"]
            ):
                contactos.append({
                    "agente": gestion["agente_contacto"],
                    "fecha": gestion["primer_contacto"]
                })

        if not contactos:
            return None, None

        contactos.sort(key=lambda x: x["fecha"])

        primero = contactos[0]

        return primero["agente"], primero["fecha"]

    agente_1, primer_contacto_1 = obtener_primer_contacto(
        proteccion_1
    )

    agente_2, primer_contacto_2 = obtener_primer_contacto(
        proteccion_2
    )

    cur = conn.cursor()

    try:
        # Insertar o actualizar solamente casos pendientes
        cur.execute("""
            INSERT INTO duplicados_oportunidades (
                id_oportunidad_1,
                id_oportunidad_2,
                similitud,
                estado,
                agente_1,
                agente_2,
                primer_contacto_1,
                primer_contacto_2,
                agente_prioritario
            )
            VALUES (
                %s, %s, %s, 'PENDIENTE',
                %s, %s, %s, %s, %s
            )

            ON CONFLICT (
                (LEAST(id_oportunidad_1, id_oportunidad_2)),
                (GREATEST(id_oportunidad_1, id_oportunidad_2))
            )

            DO UPDATE SET
                agente_1 = EXCLUDED.agente_1,
                agente_2 = EXCLUDED.agente_2,
                primer_contacto_1 = EXCLUDED.primer_contacto_1,
                primer_contacto_2 = EXCLUDED.primer_contacto_2,
                agente_prioritario = EXCLUDED.agente_prioritario

            WHERE duplicados_oportunidades.estado = 'PENDIENTE'

            RETURNING id
        """, (
            id1,
            id2,
            validacion["similitud"],
            agente_1,
            agente_2,
            primer_contacto_1,
            primer_contacto_2,
            evaluacion.get("agente_prioritario")
        ))

        fila = cur.fetchone()

        conn.commit()

        if fila:
            return {
                "ok": True,
                "registrado": True,
                "id_duplicado": fila[0],
                "estado": "PENDIENTE",
                "agente_1": agente_1,
                "agente_2": agente_2,
                "primer_contacto_1": primer_contacto_1,
                "primer_contacto_2": primer_contacto_2,
                "agente_prioritario": evaluacion.get(
                    "agente_prioritario"
                ),
                "mensaje": (
                    "Registro de duplicidad comercial "
                    "guardado correctamente."
                )
            }

        return {
            "ok": True,
            "registrado": False,
            "estado": "YA_REVISADO",
            "mensaje": (
                "El caso ya existe y no está pendiente. "
                "No se modificó la decisión registrada."
            )
        }

    except Exception:
        conn.rollback()
        raise

    finally:
        cur.close()
def verificar_bloqueo_duplicado(conn, id_match, agente):
    """
    Verifica si un agente puede gestionar un match
    relacionado con posibles duplicados pendientes.

    No modifica registros ni reservas.
    """

    cur = conn.cursor()

    try:
        # 1. Comprobar que el match existe
        cur.execute("""
            SELECT oportunidad_a, oportunidad_b
            FROM matches
            WHERE id = %s
        """, (id_match,))

        match = cur.fetchone()

        if not match:
            return {
                "ok": False,
                "permitido": False,
                "motivo": "MATCH_NO_ENCONTRADO",
                "mensaje": "El match solicitado no existe."
            }

        oportunidad_a, oportunidad_b = match
        # Verificar activacion comercial
        cur.execute("""
            SELECT id
            FROM oportunidades
            WHERE id IN (%s, %s)
              AND activa_comercialmente = FALSE
            LIMIT 1
        """, (
            oportunidad_a,
            oportunidad_b
        ))

        oportunidad_inactiva = cur.fetchone()

        if oportunidad_inactiva:
            return {
                "ok": True,
                "permitido": False,
                "motivo": "OPORTUNIDAD_DESACTIVADA",
                "id_oportunidad": oportunidad_inactiva[0],
                "mensaje": (
                    "Este match contiene una oportunidad "
                    "desactivada comercialmente por una "
                    "decision administrativa."
                )
            }

        # 2. Buscar duplicados pendientes relacionados
        cur.execute("""
            SELECT
                id,
                agente_prioritario
            FROM duplicados_oportunidades
            WHERE estado = 'PENDIENTE'
              AND (
                  id_oportunidad_1 IN (%s, %s)
                  OR id_oportunidad_2 IN (%s, %s)
              )
            ORDER BY id
        """, (
            oportunidad_a,
            oportunidad_b,
            oportunidad_a,
            oportunidad_b
        ))

        duplicados = cur.fetchall()

        if not duplicados:
            return {
                "ok": True,
                "permitido": True,
                "motivo": "SIN_DUPLICADOS_PENDIENTES",
                "id_duplicado": None,
                "agente_prioritario": None,
                "mensaje": (
                    "No existen duplicados pendientes "
                    "relacionados con este match."
                )
            }

        # 3. Evaluar cada duplicado pendiente
        for id_duplicado, agente_prioritario in duplicados:

            if agente_prioritario is None:
                return {
                    "ok": True,
                    "permitido": False,
                    "motivo": "PENDIENTE_REVISION",
                    "id_duplicado": id_duplicado,
                    "agente_prioritario": None,
                    "mensaje": (
                        "Existe un posible duplicado pendiente "
                        "de revisión comercial."
                    )
                }

            if agente == agente_prioritario:
                continue

            # 4. Comprobar colaboración aprobada
            cur.execute("""
                SELECT 1
                FROM colaboraciones_matches
                WHERE id_match = %s
                  AND estado = 'APROBADA'
                  AND agente_colaborador = %s
                  AND agente_principal = %s
                LIMIT 1
            """, (
                id_match,
                agente,
                agente_prioritario
            ))

            colaboracion = cur.fetchone()

            if False:
                continue

            return {
                "ok": True,
                "permitido": False,
                "motivo": "PRIORIDAD_OTRO_AGENTE",
                "id_duplicado": id_duplicado,
                "agente_prioritario": agente_prioritario,
                "mensaje": (
                    "La oportunidad esta relacionada con un "
                    "posible duplicado gestionado por otro agente."
                )
            }

        # 5. Todas las verificaciones fueron satisfactorias
        return {
            "ok": True,
            "permitido": True,
            "motivo": "AUTORIZADO",
            "id_duplicado": None,
            "agente_prioritario": agente,
            "mensaje": (
                "El agente puede continuar con la gestion, "
                "sujeto a las reglas normales de reserva."
            )
        }

    finally:
        cur.close()
def reportar_duplicado_manual(
    conn,
    id_oportunidad_1,
    id_oportunidad_2,
    agente,
    motivo,
    evidencias=None
):
    """
    Registra un reporte manual de posible duplicidad.

    No modifica reservas, contactos ni prioridades.
    """

    if id_oportunidad_1 == id_oportunidad_2:
        raise ValueError(
            "No se puede reportar una oportunidad contra si misma"
        )

    if not motivo or len(motivo.strip()) < 15:
        raise ValueError(
            "El motivo debe contener al menos 15 caracteres"
        )

    cur = conn.cursor()

    try:
        # Comprobar que ambas oportunidades existen
        cur.execute("""
            SELECT COUNT(*)
            FROM oportunidades
            WHERE id IN (%s, %s)
        """, (
            id_oportunidad_1,
            id_oportunidad_2
        ))

        cantidad = cur.fetchone()[0]

        if cantidad != 2:
            raise ValueError(
                "Una o ambas oportunidades no existen"
            )

        # Evitar reportes pendientes repetidos del mismo agente
        cur.execute("""
            SELECT id
            FROM reportes_duplicados_manuales
            WHERE agente_reporta = %s
              AND estado IN (
                  'REPORTADO',
                  'VALIDACION_AUTOMATICA',
                  'PENDIENTE_REVISION'
              )
              AND (
                  (
                      id_oportunidad_1 = %s
                      AND id_oportunidad_2 = %s
                  )
                  OR
                  (
                      id_oportunidad_1 = %s
                      AND id_oportunidad_2 = %s
                  )
              )
            LIMIT 1
        """, (
            agente,
            id_oportunidad_1,
            id_oportunidad_2,
            id_oportunidad_2,
            id_oportunidad_1
        ))

        existente = cur.fetchone()

        if existente:
            return {
                "ok": True,
                "registrado": False,
                "id_reporte": existente[0],
                "mensaje": (
                    "Ya existe un reporte pendiente "
                    "de este agente para estas oportunidades."
                )
            }

        # Registrar reporte sin bloquear oportunidades
        cur.execute("""
            INSERT INTO reportes_duplicados_manuales (
                id_oportunidad_1,
                id_oportunidad_2,
                agente_reporta,
                motivo,
                evidencias,
                estado
            )
            VALUES (%s, %s, %s, %s, %s, 'REPORTADO')
            RETURNING id
        """, (
            id_oportunidad_1,
            id_oportunidad_2,
            agente,
            motivo.strip(),
            evidencias
        ))

        id_reporte = cur.fetchone()[0]

        conn.commit()

        return {
            "ok": True,
            "registrado": True,
            "id_reporte": id_reporte,
            "estado": "REPORTADO",
            "mensaje": (
                "Reporte recibido correctamente. "
                "No se han modificado las gestiones comerciales."
            )
        }

    except Exception:
        conn.rollback()
        raise

    finally:
        cur.close()
def verificar_evidencias_reporte_manual(conn, id_reporte):
    """
    Verifica las evidencias originales y evalúa la
    compatibilidad comercial de un reporte manual.

    SOLO LECTURA.
    No modifica reportes, reservas, contactos ni prioridades.
    """

    cur = conn.cursor()

    try:
        # 1. Obtener reporte
        cur.execute("""
            SELECT
                id_oportunidad_1,
                id_oportunidad_2,
                agente_reporta,
                motivo,
                evidencias,
                estado
            FROM reportes_duplicados_manuales
            WHERE id = %s
        """, (id_reporte,))

        reporte = cur.fetchone()

        if not reporte:
            return {
                "ok": False,
                "mensaje": "El reporte solicitado no existe."
            }

        id1, id2, agente, motivo, evidencias, estado = reporte

        # 2. Consultar oportunidades y mensajes originales
        cur.execute("""
            SELECT
                o.id,
                o.tipo,
                o.message_id,
                o.chat_name,
                o.sender_name,
                o.descripcion,
                m.message_id,
                m.chat_name,
                m.sender_name,
                m.text,
                m.ts
            FROM oportunidades o
            LEFT JOIN messages m
                ON m.message_id = o.message_id
            WHERE o.id IN (%s, %s)
            ORDER BY o.id
        """, (id1, id2))

        filas = cur.fetchall()

        if len(filas) != 2:
            return {
                "ok": False,
                "mensaje": "No se encontraron ambas oportunidades."
            }

        resultados = []
        mensajes_verificados = 0
        tipos_por_id = {}

        # 3. Analizar cada oportunidad
        for fila in filas:

            (
                id_oportunidad,
                tipo,
                message_id,
                chat_oportunidad,
                remitente_oportunidad,
                descripcion,
                message_id_original,
                chat_original,
                remitente_original,
                texto_original,
                fecha_original
            ) = fila

            tipos_por_id[id_oportunidad] = tipo

            mensaje_encontrado = (
                message_id_original is not None
                and bool(texto_original)
            )

            chat_coincide = (
                normalizar(chat_oportunidad) == normalizar(chat_original)
                if chat_oportunidad and chat_original
                else None
            )

            remitente_coincide = (
                normalizar(remitente_oportunidad) == normalizar(remitente_original)
                if remitente_oportunidad and remitente_original
                else None
            )

            similitud_texto = (
                round(similitud(descripcion, texto_original) * 100, 2)
                if mensaje_encontrado
                else None
            )

            procedencia_consistente = (
                mensaje_encontrado
                and chat_coincide is not False
                and remitente_coincide is not False
            )

            if procedencia_consistente:
                mensajes_verificados += 1

            resultados.append({
                "id_oportunidad": id_oportunidad,
                "tipo": tipo,
                "message_id": message_id,
                "mensaje_original_encontrado": mensaje_encontrado,
                "procedencia_consistente": procedencia_consistente,
                "chat_coincide": chat_coincide,
                "remitente_coincide": remitente_coincide,
                "similitud_descripcion_original": similitud_texto,
                "texto_original": (
                    texto_original if mensaje_encontrado else None
                ),
                "fecha_original": fecha_original
            })

        # 4. Clasificar evidencias
        if mensajes_verificados == 2:
            estado_evidencia = "EVIDENCIA_VERIFICADA"
        elif mensajes_verificados == 1:
            estado_evidencia = "EVIDENCIA_PARCIAL"
        else:
            estado_evidencia = "EVIDENCIA_NO_VERIFICABLE"

        # 5. Evaluar compatibilidad comercial
        tipo_1 = tipos_por_id.get(id1)
        tipo_2 = tipos_por_id.get(id2)

        compatibilidad = evaluar_compatibilidad_duplicado(
            tipo_1,
            tipo_2
        )

        tipos_incompatibles = (
            compatibilidad["compatible"] is False
        )

        # 6. Determinar resultado de la evaluación
        if tipos_incompatibles and mensajes_verificados == 2:

            estado_evaluacion = "RECHAZADO"
            motivo_evaluacion = "TIPOS_INCOMPATIBLES"
            requiere_revision = False

            mensaje = (
                "Reporte de duplicidad rechazado en la evaluacion. "
                "Una oportunidad corresponde a BUSCO y la otra a VENDO. "
                "No constituyen un duplicado comercial."
            )

        elif compatibilidad["compatible"] is None:

            estado_evaluacion = "PENDIENTE_REVISION"
            motivo_evaluacion = "TIPO_INDETERMINADO"
            requiere_revision = True

            mensaje = (
                "No fue posible determinar la compatibilidad "
                "comercial de las oportunidades."
            )

        else:

            estado_evaluacion = "PENDIENTE_REVISION"
            motivo_evaluacion = (
                "EVIDENCIA_INSUFICIENTE"
                if mensajes_verificados < 2
                else "CONTINUAR_EVALUACION"
            )
            requiere_revision = True

            mensaje = (
                "Verificacion completada. "
                "El reporte requiere evaluacion adicional."
            )

        # 7. Respuesta
        return {
            "ok": True,
            "id_reporte": id_reporte,
            "agente_reporta": agente,

            # Estado real almacenado en la base de datos
            "estado_reporte": estado,

            # Resultado calculado, sin modificar la base de datos
            "estado_evaluacion": estado_evaluacion,
            "motivo_evaluacion": motivo_evaluacion,

            "estado_evidencia": estado_evidencia,
            "mensajes_verificados": mensajes_verificados,
            "total_oportunidades": len(resultados),

            "tipo_oportunidad_1": tipo_1,
            "tipo_oportunidad_2": tipo_2,

            "compatibilidad_comercial": compatibilidad,

            "evidencia_declarada": {
                "motivo": motivo,
                "evidencias": evidencias
            },

            "evidencia_original": resultados,
            "requiere_revision": requiere_revision,
            "afecta_proteccion_comercial": False,
            "mensaje": mensaje
        }

    finally:
        cur.close()
def evaluar_compatibilidad_duplicado(tipo_1, tipo_2):
    tipo_1 = (tipo_1 or "").strip().upper()
    tipo_2 = (tipo_2 or "").strip().upper()

    tipos_validos = {"BUSCO", "VENDO"}

    if tipo_1 not in tipos_validos or tipo_2 not in tipos_validos:
        return {
            "compatible": None,
            "motivo": "TIPO_INDETERMINADO"
        }

    if tipo_1 != tipo_2:
        return {
            "compatible": False,
            "motivo": "TIPOS_INCOMPATIBLES"
        }

    return {
        "compatible": True,
        "motivo": "CONTINUAR_EVALUACION"
    }
def validar_reporte_duplicado_manual(conn, id_reporte):
    """
    Analiza un reporte manual de posible duplicidad.

    Solo lectura.
    No modifica estados, contactos, reservas ni prioridades.
    """

    cur = conn.cursor()

    try:
        # 1. Consultar el reporte
        cur.execute("""
            SELECT
                id_oportunidad_1,
                id_oportunidad_2,
                agente_reporta,
                motivo,
                evidencias,
                estado
            FROM reportes_duplicados_manuales
            WHERE id = %s
        """, (id_reporte,))

        reporte = cur.fetchone()

        if not reporte:
            return {
                "ok": False,
                "mensaje": "El reporte solicitado no existe."
            }

        id1, id2, agente, motivo, evidencias, estado = reporte

        # 2. Consultar las oportunidades
        cur.execute("""
            SELECT
                id,
                tipo,
                descripcion,
                latitud,
                longitud,
                tipo_inmueble,
                habitaciones
            FROM oportunidades
            WHERE id IN (%s, %s)
        """, (id1, id2))

        filas = cur.fetchall()

        if len(filas) != 2:
            return {
                "ok": False,
                "mensaje": (
                    "No se encontraron ambas oportunidades."
                )
            }

        oportunidades = {
            fila[0]: fila
            for fila in filas
        }

        primera = oportunidades[id1]
        segunda = oportunidades[id2]

        (
            _, tipo1, desc1, lat1, lon1,
            inmueble1, habitaciones1
        ) = primera

        (
            _, tipo2, desc2, lat2, lon2,
            inmueble2, habitaciones2
        ) = segunda

        # 3. Analizar coincidencias
        criterios = {}

        criterios["misma_operacion"] = (
            normalizar(tipo1) == normalizar(tipo2)
        )

        criterios["mismas_coordenadas"] = (
            lat1 is not None
            and lon1 is not None
            and lat2 is not None
            and lon2 is not None
            and Decimal(str(lat1)) == Decimal(str(lat2))
            and Decimal(str(lon1)) == Decimal(str(lon2))
        )

        criterios["mismo_tipo_inmueble"] = (
            normalizar(inmueble1) == normalizar(inmueble2)
            if inmueble1 and inmueble2
            else None
        )

        criterios["mismas_habitaciones"] = (
            habitaciones1 == habitaciones2
            if habitaciones1 is not None
            and habitaciones2 is not None
            else None
        )

        puntuacion = similitud(desc1, desc2)

        # 4. Clasificar indicios
        coincidencias = sum(
            1 for valor in criterios.values()
            if valor is True
        )

        datos_disponibles = sum(
            1 for valor in criterios.values()
            if valor is not None
        )

        if datos_disponibles < 3:
            nivel = "DATOS_INSUFICIENTES"

        elif coincidencias == 4 and puntuacion >= 0.85:
            nivel = "INDICIOS_ALTOS"

        elif coincidencias >= 3 and puntuacion >= 0.65:
            nivel = "INDICIOS_MEDIOS"

        else:
            nivel = "INDICIOS_BAJOS"

        # 5. Buscar expediente automatico existente
        cur.execute("""
            SELECT id, estado
            FROM duplicados_oportunidades
            WHERE
                (
                    id_oportunidad_1 = %s
                    AND id_oportunidad_2 = %s
                )
                OR
                (
                    id_oportunidad_1 = %s
                    AND id_oportunidad_2 = %s
                )
            LIMIT 1
        """, (id1, id2, id2, id1))

        duplicado = cur.fetchone()

        return {
            "ok": True,
            "id_reporte": id_reporte,
            "agente_reporta": agente,
            "estado_reporte": estado,
            "nivel_indicios": nivel,
            "similitud": round(puntuacion * 100, 2),
            "criterios": criterios,
            "expediente_automatico": (
                {
                    "id": duplicado[0],
                    "estado": duplicado[1]
                }
                if duplicado
                else None
            ),
            "requiere_revision": True,
            "mensaje": (
                "Analisis tecnico completado. "
                "El reporte no modifica derechos comerciales."
            )
        }

    finally:
        cur.close()
def listar_reportes_pendientes_gerente(conn):
    """
    Lista los reportes manuales pendientes
    de intervencion del gerente.

    Excluye los reportes cuya compatibilidad
    de tipos sea explicitamente False.

    SOLO LECTURA.
    No modifica reportes, oportunidades,
    reservas ni derechos comerciales.
    """

    cur = conn.cursor()

    try:
        cur.execute("""
            SELECT
                r.id,
                r.fecha_reporte,
                r.agente_reporta,
                r.motivo,
                r.evidencias,
                r.estado,

                r.id_oportunidad_1,
                o1.tipo,
                o1.descripcion,

                r.id_oportunidad_2,
                o2.tipo,
                o2.descripcion

            FROM reportes_duplicados_manuales r

            LEFT JOIN oportunidades o1
                ON o1.id = r.id_oportunidad_1

            LEFT JOIN oportunidades o2
                ON o2.id = r.id_oportunidad_2

            WHERE
                r.estado = 'REPORTADO'
                AND r.decision IS NULL

            ORDER BY
                r.fecha_reporte ASC,
                r.id ASC
        """)

        filas = cur.fetchall()

        reportes = []

        for fila in filas:

            (
                id_reporte,
                fecha_reporte,
                agente_reporta,
                motivo,
                evidencias,
                estado,

                id_oportunidad_1,
                tipo_1,
                descripcion_1,

                id_oportunidad_2,
                tipo_2,
                descripcion_2

            ) = fila

            # ---------------------------------
            # COMPROBACION DE COMPATIBILIDAD
            # ---------------------------------

            compatibilidad = None

            if tipo_1 is not None and tipo_2 is not None:

                tipo_1_normalizado = str(tipo_1).strip().upper()
                tipo_2_normalizado = str(tipo_2).strip().upper()

                # Tipos expresamente incompatibles
                tipos_incompatibles = {
                    ("VENDO", "BUSCO"),
                    ("BUSCO", "VENDO")
                }

                if (
                    tipo_1_normalizado,
                    tipo_2_normalizado
                ) in tipos_incompatibles:

                    compatibilidad = False

                elif tipo_1_normalizado == tipo_2_normalizado:
                    compatibilidad = True

            # Excluir solamente incompatibilidad explicita
            if compatibilidad is False:
                continue

            # ---------------------------------
            # CONSTRUCCION DEL REPORTE
            # ---------------------------------

            reportes.append({
                "id_reporte": id_reporte,
                "fecha_reporte": (
                    fecha_reporte.isoformat()
                    if fecha_reporte
                    else None
                ),
                "agente_reporta": agente_reporta,
                "motivo": motivo,
                "evidencias": evidencias,
                "estado": estado,

                "oportunidad_1": {
                    "id": id_oportunidad_1,
                    "tipo": tipo_1,
                    "descripcion": descripcion_1
                },

                "oportunidad_2": {
                    "id": id_oportunidad_2,
                    "tipo": tipo_2,
                    "descripcion": descripcion_2
                }
            })

        return {
            "ok": True,
            "total_pendientes": len(reportes),
            "reportes": reportes
        }

    finally:
        cur.close()
def obtener_expediente_gerente(conn, id_reporte):
    """
    Expediente completo de un reporte manual
    de posible duplicidad.

    Incluye:
    - Reporte y oportunidades.
    - Mensajes originales.
    - Matches relacionados.
    - Gestiones comerciales.
    - Contactos registrados.
    - Informacion de reservas.

    SOLO LECTURA.
    No modifica registros ni derechos comerciales.
    """

    cur = conn.cursor()

    try:

        # =========================================
        # 1. REPORTE Y OPORTUNIDADES
        # =========================================

        cur.execute("""
            SELECT
                r.id,
                r.fecha_reporte,
                r.agente_reporta,
                r.motivo,
                r.evidencias,
                r.estado,
                r.decision,

                r.id_oportunidad_1,
                o1.tipo,
                o1.descripcion,
                o1.message_id,

                r.id_oportunidad_2,
                o2.tipo,
                o2.descripcion,
                o2.message_id

            FROM reportes_duplicados_manuales r

            LEFT JOIN oportunidades o1
                ON o1.id = r.id_oportunidad_1

            LEFT JOIN oportunidades o2
                ON o2.id = r.id_oportunidad_2

            WHERE r.id = %s
        """, (id_reporte,))

        fila = cur.fetchone()

        if not fila:
            return {
                "ok": False,
                "mensaje": "No existe el reporte solicitado."
            }

        (
            id_reporte,
            fecha_reporte,
            agente_reporta,
            motivo,
            evidencias,
            estado,
            decision,

            id_oportunidad_1,
            tipo_1,
            descripcion_1,
            message_id_1,

            id_oportunidad_2,
            tipo_2,
            descripcion_2,
            message_id_2
        ) = fila

        # =========================================
        # 2. MENSAJES ORIGINALES
        # =========================================

        def recuperar_mensaje_original(message_id):

            resultado = {
                "message_id": message_id,
                "estado": "NO_ENCONTRADO",
                "encontrado": False,
                "chat": None,
                "remitente": None,
                "texto": None,
                "fecha_original": None
            }

            if message_id is None:
                return resultado

            cur.execute("""
                SELECT
                    message_id,
                    chat_name,
                    sender_name,
                    text,
                    ts
                FROM messages
                WHERE message_id = %s
            """, (message_id,))

            mensaje = cur.fetchone()

            if not mensaje:
                return resultado

            id_mensaje, chat, remitente, texto, fecha = mensaje

            estado = "ENCONTRADO"

            if (
                not chat
                or not remitente
                or not texto
                or fecha is None
            ):
                estado = "INCOMPLETO"

            return {
                "message_id": id_mensaje,
                "estado": estado,
                "encontrado": True,
                "chat": chat,
                "remitente": remitente,
                "texto": texto,
                "fecha_original": fecha
            }

        mensaje_1 = recuperar_mensaje_original(message_id_1)
        mensaje_2 = recuperar_mensaje_original(message_id_2)

        # =========================================
        # 3. MATCHES RELACIONADOS
        # =========================================

        cur.execute("""
            SELECT
                id,
                oportunidad_a,
                oportunidad_b,
                estado,
                fecha
            FROM matches
            WHERE
                oportunidad_a IN (%s, %s)
                OR oportunidad_b IN (%s, %s)
            ORDER BY id
        """, (
            id_oportunidad_1,
            id_oportunidad_2,
            id_oportunidad_1,
            id_oportunidad_2
        ))

        filas_matches = cur.fetchall()

        matches_relacionados = []
        gestiones = []
        contactos = []
        reservas = []

        # =========================================
        # 4. GESTIONES Y CONTACTOS
        # =========================================

        for fila_match in filas_matches:

            (
                id_match,
                oportunidad_a,
                oportunidad_b,
                estado_match,
                fecha_match
            ) = fila_match

            matches_relacionados.append({
                "id_match": id_match,
                "oportunidad_a": oportunidad_a,
                "oportunidad_b": oportunidad_b,
                "estado": estado_match,
                "fecha": (
                    fecha_match.isoformat()
                    if fecha_match
                    else None
                )
            })

            # -------------------------------------
            # GESTION COMERCIAL
            # -------------------------------------

            cur.execute("""
                SELECT
                    id,
                    id_match,
                    estado,
                    usuario,
                    fecha_contacto,
                    fecha_asignacion,
                    fecha_vencimiento_reserva,
                    ultima_accion,
                    reasignaciones,
                    asignacion_automatica
                FROM gestion_matches
                WHERE id_match = %s
                ORDER BY id
            """, (id_match,))

            for gestion in cur.fetchall():

                (
                    id_gestion,
                    id_match_gestion,
                    estado_gestion,
                    usuario,
                    fecha_contacto,
                    fecha_asignacion,
                    fecha_vencimiento,
                    ultima_accion,
                    reasignaciones,
                    asignacion_automatica
                ) = gestion

                gestiones.append({
                    "id_gestion": id_gestion,
                    "id_match": id_match_gestion,
                    "estado": estado_gestion,
                    "agente": usuario,
                    "fecha_contacto": (
                        fecha_contacto.isoformat()
                        if fecha_contacto
                        else None
                    ),
                    "fecha_asignacion": (
                        fecha_asignacion.isoformat()
                        if fecha_asignacion
                        else None
                    ),
                    "ultima_accion": (
                        ultima_accion.isoformat()
                        if ultima_accion
                        else None
                    ),
                    "reasignaciones": reasignaciones,
                    "asignacion_automatica": asignacion_automatica
                })

                reservas.append({
                    "id_match": id_match_gestion,
                    "agente": usuario,
                    "fecha_asignacion": (
                        fecha_asignacion.isoformat()
                        if fecha_asignacion
                        else None
                    ),
                    "fecha_vencimiento": (
                        fecha_vencimiento.isoformat()
                        if fecha_vencimiento
                        else None
                    )
                })

            # -------------------------------------
            # CONTACTOS COMERCIALES
            # -------------------------------------

            cur.execute("""
                SELECT
                    id,
                    id_match,
                    fecha,
                    agente,
                    interlocutor,
                    medio,
                    resultado,
                    resumen,
                    proxima_accion,
                    fecha_proxima_accion
                FROM contactos_matches
                WHERE id_match = %s
                ORDER BY fecha ASC, id ASC
            """, (id_match,))

            for contacto in cur.fetchall():

                (
                    id_contacto,
                    id_match_contacto,
                    fecha_contacto,
                    agente,
                    interlocutor,
                    medio,
                    resultado,
                    resumen,
                    proxima_accion,
                    fecha_proxima_accion
                ) = contacto

                contactos.append({
                    "id_contacto": id_contacto,
                    "id_match": id_match_contacto,
                    "fecha": (
                        fecha_contacto.isoformat()
                        if fecha_contacto
                        else None
                    ),
                    "agente": agente,
                    "interlocutor": interlocutor,
                    "medio": medio,
                    "resultado": resultado,
                    "resumen": resumen,
                    "proxima_accion": proxima_accion,
                    "fecha_proxima_accion": (
                        fecha_proxima_accion.isoformat()
                        if fecha_proxima_accion
                        else None
                    )
                })

        # =========================================
        # 5. SITUACION COMERCIAL
        # =========================================

        if not matches_relacionados:
            estado_comercial = "SIN_MATCHES_RELACIONADOS"
        else:
            estado_comercial = "MATCHES_RELACIONADOS"

        # =========================================
        # 6. RESPUESTA FINAL
        # =========================================

        return {
            "ok": True,
            "id_reporte": id_reporte,

            "reporte": {
                "fecha_reporte": (
                    fecha_reporte.isoformat()
                    if fecha_reporte
                    else None
                ),
                "agente_reporta": agente_reporta,
                "motivo": motivo,
                "evidencias": evidencias,
                "estado": estado,
                "decision": decision
            },

            "oportunidad_1": {
                "id": id_oportunidad_1,
                "tipo": tipo_1,
                "descripcion": descripcion_1,
                "message_id": message_id_1,
                "mensaje_original": mensaje_1
            },

            "oportunidad_2": {
                "id": id_oportunidad_2,
                "tipo": tipo_2,
                "descripcion": descripcion_2,
                "message_id": message_id_2,
                "mensaje_original": mensaje_2
            },

            "situacion_comercial": {
                "estado": estado_comercial,
                "matches_encontrados": len(matches_relacionados),
                "matches": matches_relacionados,
                "gestiones": gestiones,
                "contactos": contactos,
                "reservas": reservas
            }
        }

    finally:
        cur.close()
def registrar_decision_gerente(
    id_reporte: int,
    decision: str,
    motivo_decision: str,
    revisado_por: str
):
    """
    Registra la decisión administrativa sobre un reporte
    manual de posible duplicidad.

    Si se confirma un duplicado sin actividad comercial:
    - Conserva activa la oportunidad más antigua.
    - Desactiva comercialmente la más reciente.
    - No asigna prioridad comercial.
    - Conserva ambas oportunidades y su historial.

    Si existe actividad comercial, no desactiva ninguna
    oportunidad y exige revisión adicional.
    """

    import os
    import psycopg2

    # =========================================
    # 1. VALIDACIONES
    # =========================================

    decisiones_validas = [
        "CONFIRMADO",
        "DESCARTADO",
        "REQUIERE_REVISION"
    ]

    if not isinstance(decision, str):
        raise ValueError("Decisión no válida")

    decision = decision.strip().upper()

    if decision not in decisiones_validas:
        raise ValueError("Decisión no válida")

    if not isinstance(motivo_decision, str) or not motivo_decision.strip():
        raise ValueError(
            "Debe indicar el motivo de la decisión"
        )

    if not isinstance(revisado_por, str) or not revisado_por.strip():
        raise ValueError(
            "Debe identificar al responsable de la revisión"
        )

    # =========================================
    # 2. CONEXIÓN A NEON
    # =========================================

    conn = psycopg2.connect(
        host=os.getenv("PGHOST"),
        database=os.getenv("PGDATABASE"),
        user=os.getenv("PGUSER"),
        password=os.getenv("PGPASSWORD"),
        port=os.getenv("PGPORT"),
        sslmode="require"
    )

    try:
        with conn.cursor() as cur:

            # =========================================
            # 3. BLOQUEAR REPORTE
            # =========================================

            cur.execute("""
                SELECT
                    id,
                    estado,
                    id_oportunidad_1,
                    id_oportunidad_2
                FROM reportes_duplicados_manuales
                WHERE id = %s
                FOR UPDATE
            """, (id_reporte,))

            reporte = cur.fetchone()

            if not reporte:
                raise ValueError(
                    "El reporte no existe"
                )

            (
                id_reporte_db,
                estado_actual,
                id_oportunidad_1,
                id_oportunidad_2
            ) = reporte

            if estado_actual not in [
                "REPORTADO",
                "PENDIENTE_REVISION"
            ]:
                raise ValueError(
                    "Este reporte no admite una nueva decisión gerencial"
                )

            # Valores iniciales de respuesta
            oportunidad_principal = None
            oportunidad_desactivada = None

            # =========================================
            # 4. PROCESAR CONFIRMADO
            # =========================================

            if decision == "CONFIRMADO":

                if id_oportunidad_1 == id_oportunidad_2:
                    raise ValueError(
                        "Un reporte no puede comparar una oportunidad consigo misma"
                    )

                # Bloquear oportunidades y recuperar datos
                cur.execute("""
                    SELECT
                        id,
                        tipo,
                        fecha_detectada,
                        activa_comercialmente
                    FROM oportunidades
                    WHERE id IN (%s, %s)
                    ORDER BY id
                    FOR UPDATE
                """, (
                    id_oportunidad_1,
                    id_oportunidad_2
                ))

                oportunidades = cur.fetchall()

                if len(oportunidades) != 2:
                    raise ValueError(
                        "No se encontraron ambas oportunidades"
                    )

                op1, op2 = oportunidades

                # =====================================
                # 5. VALIDAR TIPOS
                # =====================================

                if op1[1] != op2[1]:
                    raise ValueError(
                        "No se pueden confirmar como duplicadas "
                        "oportunidades de tipos diferentes"
                    )

                if op1[1] not in ("VENDO", "BUSCO"):
                    raise ValueError(
                        "Tipo de oportunidad no admitido"
                    )

                if not op1[3] or not op2[3]:
                    raise ValueError(
                        "Una de las oportunidades ya está inactiva. "
                        "Se requiere revisión administrativa."
                    )

                # =====================================
                # 6. BUSCAR MATCHES RELACIONADOS
                # =====================================

                cur.execute("""
                    SELECT id
                    FROM matches
                    WHERE
                        oportunidad_a IN (%s, %s)
                        OR oportunidad_b IN (%s, %s)
                """, (
                    id_oportunidad_1,
                    id_oportunidad_2,
                    id_oportunidad_1,
                    id_oportunidad_2
                ))

                ids_matches = [
                    fila[0] for fila in cur.fetchall()
                ]

                # =====================================
                # 7. COMPROBAR ACTIVIDAD COMERCIAL
                # =====================================

                # 7.1. Verificar gestiones y contactos
                # relacionados con ambas oportunidades.

                if ids_matches:

                    cur.execute("""
                        SELECT EXISTS (
                            SELECT 1
                            FROM gestion_matches
                            WHERE id_match = ANY(%s)
                        )
                    """, (ids_matches,))

                    existen_gestiones = cur.fetchone()[0]

                    cur.execute("""
                        SELECT EXISTS (
                            SELECT 1
                            FROM contactos_matches
                            WHERE id_match = ANY(%s)
                        )
                    """, (ids_matches,))

                    existen_contactos = cur.fetchone()[0]

                    if existen_gestiones or existen_contactos:
                        raise ValueError(
                            "Existen gestiones o contactos comerciales "
                            "relacionados. El gerente debe revisar "
                            "la prioridad antes de desactivar."
                        )

                # =====================================
                # 7.2. VERIFICAR PRIORIDADES EXISTENTES
                # =====================================

                cur.execute("""
                    SELECT
                        id,
                        agente_prioritario,
                        oportunidad_principal
                    FROM duplicados_oportunidades
                    WHERE
                        (
                            id_oportunidad_1 IN (%s, %s)
                            OR id_oportunidad_2 IN (%s, %s)
                        )
                        AND (
                            agente_prioritario IS NOT NULL
                            OR oportunidad_principal IS NOT NULL
                        )
                    LIMIT 1
                """, (
                    id_oportunidad_1,
                    id_oportunidad_2,
                    id_oportunidad_1,
                    id_oportunidad_2
                ))

                prioridad_existente = cur.fetchone()

                if prioridad_existente:
                    raise ValueError(
                        "Existe una prioridad comercial o una "
                        "oportunidad principal previamente registrada. "
                        "El gerente debe revisar el caso antes "
                        "de desactivar automáticamente."
                    )

                # =====================================
                # 8. DETERMINAR ORDEN DE PUBLICACIÓN
                # =====================================

                # fecha_detectada es la referencia principal.
                # El ID se utiliza como desempate.

                def clave_orden(oportunidad):
                    id_op, tipo, fecha, activa = oportunidad

                    return (
                        fecha is None,
                        fecha,
                        id_op
                    )

                oportunidades_ordenadas = sorted(
                    oportunidades,
                    key=clave_orden
                )

                oportunidad_principal = oportunidades_ordenadas[0][0]
                oportunidad_desactivada = oportunidades_ordenadas[1][0]

                # =====================================
                # 9. DESACTIVAR SEGUNDA PUBLICACIÓN
                # =====================================

                cur.execute("""
                    UPDATE oportunidades
                    SET activa_comercialmente = FALSE
                    WHERE id = %s
                """, (oportunidad_desactivada,))

                nuevo_estado = "CONFIRMADO"

            elif decision == "DESCARTADO":
                nuevo_estado = "DESCARTADO"

            else:
                nuevo_estado = "PENDIENTE_REVISION"

            # =========================================
            # 10. REGISTRAR DECISIÓN ADMINISTRATIVA
            # =========================================

            cur.execute("""
                UPDATE reportes_duplicados_manuales
                SET
                    estado = %s,
                    decision = %s,
                    motivo_decision = %s,
                    revisado_por = %s,
                    fecha_revision = CURRENT_TIMESTAMP
                WHERE id = %s
            """, (
                nuevo_estado,
                decision,
                motivo_decision.strip(),
                revisado_por.strip(),
                id_reporte
            ))

        # =========================================
        # 11. CONFIRMAR TRANSACCIÓN
        # =========================================

        conn.commit()

        return {
            "ok": True,
            "id_reporte": id_reporte,
            "estado": nuevo_estado,
            "decision": decision,
            "revisado_por": revisado_por.strip(),
            "oportunidad_principal": oportunidad_principal,
            "oportunidad_desactivada": oportunidad_desactivada,
            "mensaje": (
                "Decisión gerencial registrada correctamente"
            )
        }

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()
