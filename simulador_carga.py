import requests
import time
import concurrent.futures
import urllib3
import sys
import threading
from config import NODOS_APP
from prometheus_client import start_http_server, Gauge

# Silenciar avisos de certificados TLS
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# =================================================================
# METRICAS PROMETHEUS (GAUGES)
# =================================================================
# Muestra los RPS teóricos que inyecta el script
DEMANDA_TARGET_RPS = Gauge('simulador_target_rps', 'RPS nominales objetivos que se estan inyectando')

# Muestra los RPS reales que están fallando en cada ciclo
PERDIDAS_REALES_RPS = Gauge('simulador_perdidas_rps', 'RPS reales de caidas medidas instantaneamente')

# Variables globales de control de hilos para el conteo interno
errores_ciclo_actual = 0
lock_errores = threading.Lock()
nodo_arrancado_at = {"102": 0, "103": 0}

def obtener_nodos_operativos():
    """Detecta contenedores encendidos. Tolera retrasos por saturacion."""
    vivos = []
    for vmid, url in NODOS_APP.items():
        try:
            requests.get(url.replace('/procesar', '/'), timeout=(0.2, 0.4))
            vivos.append(vmid)
        except requests.exceptions.ReadTimeout:
            vivos.append(vmid)  # Vivo pero colapsado de CPU. Sigue operativo.
        except requests.exceptions.ConnectionError:
            pass  # Apagado o caido completamente
            
    if not vivos:
        vivos = ["101"]  # LXC101 siempre está levantado
    return vivos

def enviar_trafico_instrumentado(url, nombre_fase):
    """Ejecuta la peticion pesada e incrementa el Gauge de perdidas si falla"""
    global errores_ciclo_actual
    try:
        r = requests.get(url, timeout=8)
        if r.status_code != 200:
            with lock_errores:
                errores_ciclo_actual += 1
    except (requests.exceptions.Timeout, requests.exceptions.ConnectionError):
        # Si la peticion expira (Timeout) o el buffer TCP rechaza (Reset), es una perdida
        with lock_errores:
            errores_ciclo_actual += 1
    except:
        with lock_errores:
            errores_ciclo_actual += 1

def ejecutar_fase_cronometrada(rps, duracion, descripcion):
    global errores_ciclo_actual, nodo_arrancado_at
    nombre_corto_fase = descripcion[:15]
    
    # Fijamos el escalon de demanda objetivo en el Gauge
    DEMANDA_TARGET_RPS.set(rps)
    
    print(f"\n=======================================================")
    print(f" [FASE] {descripcion}")
    print(f" Inyectando: {rps} RPS Estrictos | Duracion: {duracion}s")
    print(f"=======================================================")
    
    fin_fase = time.time() + duracion
    
    with concurrent.futures.ThreadPoolExecutor(max_workers=500) as executor:
        while time.time() < fin_fase:
            inicio_ciclo = time.time()
            
            # 1. Volcar los errores acumulados en el segundo anterior al Gauge y resetear
            with lock_errores:
                fallos_a_reportar = errores_ciclo_actual
                errores_ciclo_actual = 0
            
            PERDIDAS_REALES_RPS.set(fallos_a_reportar)
            
            # 2. Enrutamiento dinamico basico
            vivos = obtener_nodos_operativos()
            for vmid in vivos:
                if vmid != "101" and nodo_arrancado_at[vmid] == 0:
                    nodo_arrancado_at[vmid] = time.time()

            pool_routing = []
            if "101" in vivos and "102" in vivos and "103" not in vivos:
                if time.time() - nodo_arrancado_at["102"] < 20:
                    pool_routing = ["102", "102", "102", "101"]
                else:
                    pool_routing = ["101", "102"]
            elif "101" in vivos and "102" in vivos and "103" in vivos:
                pool_routing = ["101", "102", "103"]
            else:
                pool_routing = vivos

            # 3. Lanzar la rafaga de peticiones y calcular el reparto analítico
            reparto_ciclo = {}
            for i in range(rps):
                destino_vmid = pool_routing[i % len(pool_routing)]
                reparto_ciclo[destino_vmid] = reparto_ciclo.get(destino_vmid, 0) + 1
                executor.submit(enviar_trafico_instrumentado, NODOS_APP[destino_vmid], nombre_corto_fase)
            
            # Construir la cadena de texto con el reparto de peticiones
            distribucion_str = ", ".join([f"LXC {k} ({v} RPS)" for k, v in sorted(reparto_ciclo.items())])
            
            # Reporte por consola en cada ciclo
            print(f"   [{time.strftime('%H:%M:%S')}] Inyectando {rps} RPS | Balanceo: {distribucion_str} | Fallos ciclo anterior: {fallos_a_reportar}")

            # Sincronizacion de reloj de 1 segundo
            tiempo_usado = time.time() - inicio_ciclo
            if tiempo_usado < 1.0:
                time.sleep(1.0 - tiempo_usado)

if __name__ == "__main__":
    print("[INIT] Exportador de telemetria Gauge activo en el puerto 8000...")
    start_http_server(8000)
    
    print("[OK] Validando conexion con la infraestructura...")
    try:
        requests.get(NODOS_APP["101"], timeout=1)
    except:
        print("[ERROR] El LXC 101 no responde. Inicia Flask antes de lanzar el test.")
        sys.exit(1)
        
    print("[OK] Entorno listo. Iniciando simulación de carga...")
    time.sleep(1)

    try:
        ejecutar_fase_cronometrada(rps=3, duracion=40, descripcion="Fase 1: Carga Suave")
        ejecutar_fase_cronometrada(rps=7, duracion=45, descripcion="Fase 2: Incremento")
        ejecutar_fase_cronometrada(rps=14, duracion=55, descripcion="Fase 3: Pico Maximo")
        ejecutar_fase_cronometrada(rps=5, duracion=45, descripcion="Fase 4: Estabilizacion")
        ejecutar_fase_cronometrada(rps=2, duracion=45, descripcion="Fase 5: Caida")
        ejecutar_fase_cronometrada(rps=1, duracion=30, descripcion="Fase 6: Residual")
    except KeyboardInterrupt:
        print("\n[!] Simulacion detenida.")
        sys.exit(0)

    print("\n[FIN] Test finalizado. Revisa el histórico de datos consolidados en Grafana.")