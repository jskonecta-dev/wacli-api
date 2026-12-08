import psycopg2
import os
from zonas import distancia_km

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
                    # compatibilidad geográfica real
                    lat1 = op1[9]
                    lon1 = op1[10]
                    lat2 = op2[9]
                    lon2 = op2[10]
                    if (
                        lat1 and lon1 and
                        lat2 and lon2
                    ):
                        distancia = distancia_km(
                            lat1,
                            lon1,
                            lat2,
                            lon2
                        )
                        if distancia <= 5:
                            score += 50
                            razones.append("muy cerca geográficamente")
                        elif distancia <= 15:
                            score += 40
                            razones.append("cercanía geográfica media")
                        elif distancia <= 30:
                            score += 25
                            razones.append("razonablemente cerca")
                        elif distancia <= 50:
                            score += 10
                            razones.append("misma ciudad")
                    else:
                        # respaldo por compatibilidad
                        if op1[6] == op2[6]:
                            score += 50
                            razones.append("misma ciudad")
                    
                    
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
