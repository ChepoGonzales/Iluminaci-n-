"""
Control de iluminación interior por PWM (Daylight Harvesting) - Arequipa
Curso: Programación de Computadoras - UTP - Ciclo 2026-2

Uso:
    python main.py                 -> usa NOMBRE_CSV por defecto
    python main.py mi_archivo.csv  -> usa otro CSV
"""
import csv
import math
import os
import sys

import matplotlib.pyplot as plt
import numpy as np

# ==============================================================================
# 1. CONFIGURACIÓN Y CONSTANTES FÍSICAS (tuplas y diccionarios)
# ==============================================================================
NOMBRE_CSV = "POWER_Point_Hourly_20260708_20260715_016d39S_071d56W_LST.csv"
CARPETA_SALIDA = "resultados"

# Tupla (hora_inicio, hora_fin). La jornada es 07:00-19:00 => horas 7..18 (12 h)
HORARIO_OFICINA = (7, 19)

# Tupla con las distancias a la ventana que se barrerán en el estudio (m)
DISTANCIAS_BARRIDO = (0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0)

PARAMETROS = {
    "Ks": 105.0,            # Eficacia luminosa solar (lm/W)
    "tau_v": 0.75,          # Transmitancia visible del vidrio
    "fw": 0.30,             # Factor geométrico de ventana
    "alpha": 1.10,          # Coeficiente de extinción interior (1/m)
    "distancia_x": 2.50,    # Distancia ventana - escritorio (m)
    "setpoint_lux": 400.0,  # Iluminancia objetivo (lux)
    "lux_max_led": 450.0,   # Aporte del panel LED al 100 % (lux)
    "potencia_led": 40.0,   # Potencia nominal del panel (W)
    "potencia_controlador": 0.5,  # Consumo supuesto de la electronica de control (W)
}


# ==============================================================================
# 2. MÓDULO DE LECTURA DE DATOS (Entrada)
# ==============================================================================
def leer_datos_nasa(ruta_archivo):
    """Lee el CSV de NASA POWER (en LST), descarta -999 y horas fuera de jornada.

    Devuelve una lista de diccionarios {fecha, hora, irradiancia}.
    """
    registros = []
    leyendo_tabla = False
    descartados = 0

    with open(ruta_archivo, mode="r", encoding="utf-8") as archivo:
        for fila in csv.reader(archivo):
            if not fila:
                continue
            if fila[0] == "YEAR":          # inicio de la tabla real
                leyendo_tabla = True
                continue
            if not leyendo_tabla:          # todavía en el encabezado de texto
                continue

            anio, mes, dia, hora = (int(v) for v in fila[:4])
            irradiancia = float(fila[4])

            if irradiancia < 0:            # -999 = dato faltante de NASA
                descartados += 1
                continue
            if hora < HORARIO_OFICINA[0] or hora >= HORARIO_OFICINA[1]:
                continue                   # fuera de la jornada

            registros.append({
                "fecha": f"{dia:02d}/{mes:02d}/{anio}",
                "hora": hora,
                "irradiancia": irradiancia,
            })

    if descartados:
        print(f"[AVISO] Se descartaron {descartados} datos inválidos (-999).")
    return registros


# ==============================================================================
# 3. MÓDULO DE CÁLCULO FÍSICO Y CONTROL (Procesamiento)
# ==============================================================================
def factor_transferencia(x=None):
    """Factor k_total (lux por W/m2) para una distancia x a la ventana."""
    if x is None:
        x = PARAMETROS["distancia_x"]
    return (PARAMETROS["Ks"] * PARAMETROS["tau_v"] * PARAMETROS["fw"]
            * math.exp(-PARAMETROS["alpha"] * x))


def calcular_lux_escritorio(irradiancia, x=None):
    """Irradiancia exterior (W/m2) -> iluminancia natural en el escritorio (lux).

    Devuelve None si la lectura es inválida (negativa).
    """
    if irradiancia is None or irradiancia < 0:
        return None
    return irradiancia * factor_transferencia(x)


def calcular_control_pwm(lux_natural):
    """Control proporcional. Devuelve (PWM %, estado)."""
    if lux_natural is None:
        return -1, "ERROR_SENSOR"

    setpoint = PARAMETROS["setpoint_lux"]
    lux_max = PARAMETROS["lux_max_led"]

    if lux_natural >= setpoint:
        return 0.0, "Apagado (Exceso luz natural)"

    pwm = (setpoint - lux_natural) / lux_max * 100.0
    pwm = min(100.0, max(0.0, pwm))
    if lux_natural == 0:
        # Con 0 lux el PWM es 400/450 = 88.89 %: el LED solo debe aportar 400 lux
        return round(pwm, 2), "Maximo (Sin aporte solar)"
    return round(pwm, 2), "Ahorro (Compensacion PWM)"


def pwm_onoff(lux_natural):
    """Control binario: 0 % si hay >= setpoint, 100 % en caso contrario."""
    return 0.0 if lux_natural >= PARAMETROS["setpoint_lux"] else 100.0


def potencia_sistema(pwm_porcentaje, con_controlador=True):
    """Potencia eléctrica (W) para un ciclo de trabajo dado."""
    p = PARAMETROS["potencia_led"] * pwm_porcentaje / 100.0
    if con_controlador:
        p += PARAMETROS["potencia_controlador"]
    return p


def procesar_dataset(registros_crudos, x=None):
    """Evalúa las 3 estrategias hora por hora para una distancia x.

    Devuelve una lista de diccionarios (una fila por hora).
    """
    resultados = []
    lux_max = PARAMETROS["lux_max_led"]

    for reg in registros_crudos:
        lux_nat = calcular_lux_escritorio(reg["irradiancia"], x)
        if lux_nat is None:
            continue
        pwm_prop, estado = calcular_control_pwm(lux_nat)
        pwm_oo = pwm_onoff(lux_nat)

        resultados.append({
            "fecha": reg["fecha"],
            "hora": reg["hora"],
            "irradiancia": reg["irradiancia"],
            "lux_nat": round(lux_nat, 1),
            "pwm_onoff": pwm_oo,
            "pwm_prop": pwm_prop,
            "estado": estado,
            # Estrategia 1: fijo 100 % (sin controlador, como sistema tradicional)
            "pot_fijo": round(potencia_sistema(100.0, con_controlador=False), 2),
            "pot_onoff": round(potencia_sistema(pwm_oo), 2),
            "pot_pwm": round(potencia_sistema(pwm_prop), 2),
            "lux_total_fijo": round(lux_nat + lux_max, 1),
            "lux_total_onoff": round(lux_nat + lux_max * pwm_oo / 100.0, 1),
            "lux_total_pwm": round(lux_nat + lux_max * pwm_prop / 100.0, 1),
        })
    return resultados


def agrupar_por_dia(resultados):
    """Diccionario {fecha: [filas]} conservando el orden de aparición."""
    dias = {}
    for fila in resultados:
        dias.setdefault(fila["fecha"], []).append(fila)
    return dias


def contar_conmutaciones(resultados):
    """Cuenta cambios 0%<->100% del control On-Off, reiniciando cada día."""
    total = 0
    for filas in agrupar_por_dia(resultados).values():
        for anterior, actual in zip(filas, filas[1:]):
            if anterior["pwm_onoff"] != actual["pwm_onoff"]:
                total += 1
    return total


def calcular_metricas(resultados):
    """Métricas globales por estrategia. Devuelve un diccionario anidado."""
    setpoint = PARAMETROS["setpoint_lux"]
    metricas = {}
    for clave, etiqueta in (("fijo", "Fijo"), ("onoff", "On-Off"), ("pwm", "PWM")):
        pot = np.array([r[f"pot_{clave}"] for r in resultados])        # W durante 1 h = Wh
        lux = np.array([r[f"lux_total_{clave}"] for r in resultados])
        metricas[etiqueta] = {
            "wh": float(pot.sum()),
            "horas_bajo_meta": int(np.sum(lux < setpoint - 0.5)),
            "exceso_lux_h": float(np.sum(np.clip(lux - setpoint, 0, None))),
        }
    metricas["On-Off"]["conmutaciones"] = contar_conmutaciones(resultados)
    return metricas


def ahorro_porcentual(base, nuevo):
    return (base - nuevo) / base * 100.0 if base > 0 else 0.0


def barrido_distancia(registros, distancias=DISTANCIAS_BARRIDO):
    """Repite la simulación para cada distancia x. Devuelve lista de dicts."""
    barrido = []
    for x in distancias:
        met = calcular_metricas(procesar_dataset(registros, x))
        barrido.append({
            "x": x,
            "k_total": factor_transferencia(x),
            "wh_fijo": met["Fijo"]["wh"],
            "wh_onoff": met["On-Off"]["wh"],
            "wh_pwm": met["PWM"]["wh"],
            "ahorro_vs_fijo": ahorro_porcentual(met["Fijo"]["wh"], met["PWM"]["wh"]),
            "ahorro_vs_onoff": ahorro_porcentual(met["On-Off"]["wh"], met["PWM"]["wh"]),
        })
    return barrido


# ==============================================================================
# 4. MÓDULO DE PRUEBAS, EVIDENCIA Y EXPORTACIÓN
# ==============================================================================
def ejecutar_matriz_pruebas():
    """Matriz de pruebas con columnas esperado / obtenido / ¿correcto?"""
    g_limite = PARAMETROS["setpoint_lux"] / factor_transferencia()
    print("\n--- MATRIZ DE PRUEBAS AUTOMATIZADAS ---")
    print(f"(G límite para 400 lux en x = {PARAMETROS['distancia_x']} m: {g_limite:.1f} W/m2)\n")

    # (nombre, G, PWM esperado, estado esperado)  -> valores calculados a mano
    casos = [
        ("1. Normal (mañana)",         120.0,  48.6, "Ahorro (Compensacion PWM)"),
        ("2. Límite justo bajo 400",   264.0,   0.3, "Ahorro (Compensacion PWM)"),
        ("3. Límite justo sobre 400",  266.0,   0.0, "Apagado (Exceso luz natural)"),
        ("4. Mediodía despejado",      910.0,   0.0, "Apagado (Exceso luz natural)"),
        ("5. Sin sol (decisión dist.)",  0.0, 88.89, "Maximo (Sin aporte solar)"),
        ("6. Sensor roto (-50)",       -50.0,  -1,   "ERROR_SENSOR"),
        ("7. Dato faltante NASA (-999)", -999.0, -1, "ERROR_SENSOR"),
    ]

    print(f"{'Escenario':<30}|{'G (W/m2)':>9} |{'PWM esp.':>9} |{'PWM obt.':>9} | ¿Correcto?")
    print("-" * 78)
    aciertos = 0
    for nombre, g, pwm_esp, estado_esp in casos:
        pwm, estado = calcular_control_pwm(calcular_lux_escritorio(g))
        ok = abs(pwm - pwm_esp) < 0.1 and estado == estado_esp
        aciertos += ok
        print(f"{nombre:<30}|{g:>9} |{pwm_esp:>9} |{pwm:>9} | {'Sí' if ok else 'NO'}  ({estado})")
    print(f"\nResultado: {aciertos}/{len(casos)} pruebas correctas.")


def exportar_resultados(resultados, barrido):
    """Guarda los CSV que respaldan tablas y gráficos del informe."""
    os.makedirs(CARPETA_SALIDA, exist_ok=True)

    ruta1 = os.path.join(CARPETA_SALIDA, "resultados_horarios.csv")
    with open(ruta1, "w", newline="", encoding="utf-8") as f:
        escritor = csv.DictWriter(f, fieldnames=list(resultados[0].keys()))
        escritor.writeheader()
        escritor.writerows(resultados)

    ruta2 = os.path.join(CARPETA_SALIDA, "barrido_distancia.csv")
    with open(ruta2, "w", newline="", encoding="utf-8") as f:
        escritor = csv.DictWriter(f, fieldnames=list(barrido[0].keys()))
        escritor.writeheader()
        escritor.writerows(barrido)

    print(f"[OK] Resultados guardados en '{ruta1}' y '{ruta2}'.")


# ==============================================================================
# 5. MÓDULO DE SALIDAS: RESUMEN Y GRÁFICOS
# ==============================================================================
def mostrar_resumen(resultados):
    """Imprime el resumen energético y las métricas de calidad."""
    n_dias = len(agrupar_por_dia(resultados))
    met = calcular_metricas(resultados)

    print(f"\n--- RESUMEN ({n_dias} días, {len(resultados)} horas, "
          f"x = {PARAMETROS['distancia_x']} m) ---")
    print(f"{'Estrategia':<8}{'Energía (Wh)':>14}{'Horas <400 lux':>16}{'Exceso (lux·h)':>16}")
    for nombre in ("Fijo", "On-Off", "PWM"):
        m = met[nombre]
        print(f"{nombre:<8}{m['wh']:>14.2f}{m['horas_bajo_meta']:>16d}{m['exceso_lux_h']:>16.0f}")
    print(f"\nConmutaciones On-Off: {met['On-Off']['conmutaciones']} "
          f"({met['On-Off']['conmutaciones'] / n_dias:.1f} por día)")
    print(f"Ahorro PWM vs Fijo:   {ahorro_porcentual(met['Fijo']['wh'], met['PWM']['wh']):.2f} %")
    print(f"Ahorro PWM vs On-Off: {ahorro_porcentual(met['On-Off']['wh'], met['PWM']['wh']):.2f} %")
    return met


def grafico_respuesta_dia(resultados):
    """Gráfico 1: lux natural y PWM del primer día (filtrado por fecha)."""
    fecha, dia1 = next(iter(agrupar_por_dia(resultados).items()))
    horas = [f"{r['hora']:02d}:00" for r in dia1]

    fig, ax1 = plt.subplots(figsize=(9, 4.5))
    ax1.set_title(f"Respuesta del control PWM frente a la luz natural ({fecha})")
    ax1.set_xlabel("Hora del día")
    ax1.set_ylabel("Iluminancia natural en escritorio (lux)", color="tab:orange")
    ax1.plot(horas, [r["lux_nat"] for r in dia1], marker="o", color="tab:orange", linewidth=2)
    ax1.axhline(PARAMETROS["setpoint_lux"], color="green", linestyle="--",
                label="Meta (400 lux)")
    ax1.tick_params(axis="y", labelcolor="tab:orange")
    ax1.grid(True, alpha=0.3)
    ax1.legend(loc="upper right")

    ax2 = ax1.twinx()
    ax2.set_ylabel("Ciclo de trabajo PWM (%)", color="tab:blue")
    ax2.bar(horas, [r["pwm_prop"] for r in dia1], alpha=0.35, color="tab:blue")
    ax2.set_ylim(0, 110)
    ax2.tick_params(axis="y", labelcolor="tab:blue")

    fig.tight_layout()
    plt.savefig(os.path.join(CARPETA_SALIDA, "grafico_1_respuesta_pwm.png"), dpi=300)


def grafico_comparacion_energia(resultados, met):
    """Gráfico 2: energía total por estrategia."""
    n_dias = len(agrupar_por_dia(resultados))
    plt.figure(figsize=(7, 4.5))
    estrategias = ["Sistema fijo\n(sin control)", "Control On-Off\n(umbral 400 lux)",
                   "Control proporcional\n(PWM propuesto)"]
    consumos = [met["Fijo"]["wh"], met["On-Off"]["wh"], met["PWM"]["wh"]]
    barras = plt.bar(estrategias, consumos, color=["#d9534f", "#f0ad4e", "#5cb85c"], width=0.5)
    plt.title(f"Consumo energético acumulado ({n_dias} días, oficina)")
    plt.ylabel("Energía consumida (Wh)")
    plt.grid(axis="y", alpha=0.3)
    for barra in barras:
        plt.text(barra.get_x() + barra.get_width() / 2, barra.get_height() + max(consumos) * 0.01,
                 f"{barra.get_height():.1f} Wh", ha="center", fontweight="bold")
    plt.tight_layout()
    plt.savefig(os.path.join(CARPETA_SALIDA, "grafico_2_comparacion_energia.png"), dpi=300)


def grafico_barrido_distancia(barrido):
    """Gráfico 3: ahorro vs distancia a la ventana (resultado no trivial)."""
    xs = [b["x"] for b in barrido]
    plt.figure(figsize=(8, 4.5))
    plt.plot(xs, [b["ahorro_vs_fijo"] for b in barrido], marker="o", linewidth=2,
             color="tab:red", label="PWM vs Fijo")
    plt.plot(xs, [b["ahorro_vs_onoff"] for b in barrido], marker="s", linewidth=2,
             color="tab:green", label="PWM vs On-Off")
    plt.title("Ahorro de energía del PWM según la distancia a la ventana")
    plt.xlabel("Distancia a la ventana x (m)")
    plt.ylabel("Ahorro (%)")
    plt.grid(True, alpha=0.3)
    plt.legend()
    plt.tight_layout()
    plt.savefig(os.path.join(CARPETA_SALIDA, "grafico_3_ahorro_vs_distancia.png"), dpi=300)


def generar_graficos(resultados, barrido):
    os.makedirs(CARPETA_SALIDA, exist_ok=True)
    met = calcular_metricas(resultados)
    grafico_respuesta_dia(resultados)
    grafico_comparacion_energia(resultados, met)
    grafico_barrido_distancia(barrido)
    print(f"[OK] 3 gráficos guardados en '{CARPETA_SALIDA}/'.")
    plt.show()


def mostrar_barrido(barrido):
    print("\n--- BARRIDO DE DISTANCIA A LA VENTANA ---")
    print(f"{'x (m)':>6}{'k (lux/(W/m2))':>16}{'Fijo (Wh)':>11}{'On-Off (Wh)':>13}"
          f"{'PWM (Wh)':>10}{'Ahorro/Fijo':>13}{'Ahorro/OnOff':>14}")
    for b in barrido:
        print(f"{b['x']:>6.1f}{b['k_total']:>16.3f}{b['wh_fijo']:>11.1f}{b['wh_onoff']:>13.1f}"
              f"{b['wh_pwm']:>10.1f}{b['ahorro_vs_fijo']:>12.1f}%{b['ahorro_vs_onoff']:>13.1f}%")


# ==============================================================================
# 6. MENÚ PRINCIPAL
# ==============================================================================
def main():
    ruta_csv = sys.argv[1] if len(sys.argv) > 1 else NOMBRE_CSV

    try:
        datos_crudos = leer_datos_nasa(ruta_csv)
    except FileNotFoundError:
        print(f"No se encontró el archivo '{ruta_csv}'. Colócalo junto a main.py "
              f"o indícalo como argumento.")
        return
    except (ValueError, IndexError) as e:
        print(f"El CSV tiene un formato inesperado: {e}")
        return

    if not datos_crudos:
        print("No se encontraron registros válidos en el CSV.")
        return

    resultados = procesar_dataset(datos_crudos)
    barrido = barrido_distancia(datos_crudos)
    n_dias = len(agrupar_por_dia(resultados))
    print(f"[OK] {len(datos_crudos)} horas válidas cargadas ({n_dias} días) desde '{ruta_csv}'.")

    while True:
        print("\n=== SISTEMA DE CONTROL DE ILUMINACIÓN PWM (UTP) ===")
        print("1. Matriz de pruebas (normal, límite, error)")
        print(f"2. Resumen energético y métricas ({n_dias} días reales)")
        print("3. Barrido de distancia a la ventana")
        print("4. Generar gráficos")
        print("5. Exportar resultados a CSV")
        print("6. Salir")

        opcion = input("Seleccione una opción (1-6): ").strip()

        if opcion == "1":
            ejecutar_matriz_pruebas()
        elif opcion == "2":
            mostrar_resumen(resultados)
        elif opcion == "3":
            mostrar_barrido(barrido)
        elif opcion == "4":
            generar_graficos(resultados, barrido)
        elif opcion == "5":
            exportar_resultados(resultados, barrido)
        elif opcion == "6":
            print("Programa finalizado.")
            break
        else:
            print("Opción no válida. Intente nuevamente.")


if __name__ == "__main__":
    main()
