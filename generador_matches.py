import psycopg2
import os

def obtener_nivel(score):
    if score >= 95:
        return "MUY ALTA"
    elif 85 <= score < 95:
        return "ALTA"
    elif 70 <= score < 85:
        return "MEDIA"
    elif 50 <= score < 70:
        return "POSIBLE"
    else:
        return "BAJA"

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
            chat_name,
            sender_name,
            tipo,
            tipo_inmueble,
            ciudad,
            habitaciones,
            monto,
            latitud,
            longitud
        FROM oportunidades
    """)

    oportunidades = cur.fetchall()

    resultado = []
    matches_creados = 0

    for op1 in oportunidades:
        for op2 in oportunidades:

            if op1[0] == op2[0]:
                continue
            if op1[4] == "BUSCO" and op2[4] in ["VENDO", "ALQUILO"]:
                score = 0
                if op1[6] == op2[6]:
                    score += 50
                if op1[5] == op2[5]:
                    score += 30
                if op1[7] is not None and op2[7] is not None:
                    diferencia = abs(op1[7] - op2[7])
                    if diferencia == 0:
                        score += 20
                    elif diferencia == 1:
                        score += 10
                if score >= 50:
                    cur.execute("""
                        SELECT id
                        FROM matches
                        WHERE oportunidad_a = %s
                        AND oportunidad_b = %s
                    """,
                    (
                        op1[0],
                        op2[0]
                    ))

                    existe = cur.fetchone()
                    razones = []
                    # compatibilidad geográfica
                    op1_lat = 0
                    op1_lon = 0
                    op2_lat = 0
                    op2_lon = 0
                    if (
                        op1_lat and op1_lon and
                        op2_lat and op2_lon
                    ):
                        distancia = distancia_km(
                            op1_lat,
                            op1_lon,
                            op2_lat,
                            op2_lon
                        )
                        if distancia <= 5:
                            score += 50
                            razones.append("cercanía geográfica")
                        elif op1[6] == op2[6]:
                           razones.append("cercanía geográfica")
                    if op1[5] == op2[5]:
                        razones.append("tipo de inmueble similar")
                    if (
                        op1[7] is not None and
                        op2[7] is not None and
                        abs(op1[7] - op2[7]) <= 1
                    ):
                        razones.append("cantidad de habitaciones compatible")
                        
                    razon = ", ".join(razones)
                    
                    if not existe:
                        cur.execute("""
                            INSERT INTO matches
                            (
                                oportunidad_a,
                                oportunidad_b,
                                score,
                                razon
                            )
                            VALUES (%s, %s, %s, %s)
                        """,
                        (
                         op1[0],
                         op2[0],
                         score,
                         razon   
                        ))
                        matches_creados += 1
                    nivel = obtener_nivel(score)
                    if op1[3] and op1[2] and op2[3] and op2[2]:
                        mensaje = (
                            f"{op2[3]} del grupo '{op2[2]}' publicó una propiedad "
                            f"que podría interesar a {op1[3]} del grupo '{op1[2]}'. "
                            f"La coincidencia es {nivel.lower()} debido a {razon}. "
                            f"Se trata de una propiedad tipo {op1[5]} "
                            f"de {op1[7]} habitaciones en {op1[6]}."
                        )
                    else:
                        mensaje = (
                            f"Existe una coincidencia {nivel.lower()} "
                            f"para una propiedad tipo {op1[5]} "
                            f"de {op1[7]} habitaciones en {op1[6]}. "
                            f"La coincidencia se basa en {razon}."
                        )
                    
                    resultado.append({
                        "score": score,
                        "nivel": nivel,
                        "compatibilidad": f"{score}%",
                        "mensaje": mensaje
                    })
    conn.commit()
    cur.close()
    conn.close()
    resultado = sorted(
        resultado,
        key=lambda x: x["score"],
        reverse = True
    )
    for item in resultado:
        item.pop("score", None)
        
    return {
        "cantidad_oportunidades": len(resultado),
        "nuevas_oportunidades": matches_creados,
        "detalle_oportunidades": resultado
    }
