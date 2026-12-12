from analizador_i2 import ejecutar_analizador
from zonas import (
    poblar_zonas,
    geocodificar_zonas,
    actualizar_coordenadas_oportunidades,
    actualizar_zonas_referencia
)
from generador_matches import generar_matches


def actualizar_oportunidades():

    resultado_analizador = ejecutar_analizador()

    resultado_zonas = poblar_zonas()

    actualizar_coordenadas = actualizar_zonas_referencia()

    resultado_geocodificacion = geocodificar_zonas()

    resultado_coordenadas = actualizar_coordenadas_oportunidades()

    resultado_matches = generar_matches()

    return {
        "analizador": resultado_analizador,
        "zonas": resultado_zonas,
        "coordenadas": actualizar_coordenadas,
        "geocodificacion": resultado_geocodificacion,
        "coordenadas": resultado_coordenadas,
        "matches": {
            "nuevas_oportunidades":
                resultado_matches.get(
                    "nuevas_oportunidades",
                    0
                )
        }
    }
