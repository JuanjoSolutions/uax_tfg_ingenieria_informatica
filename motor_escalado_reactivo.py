import requests
import time
import numpy as np
import urllib3
from config import PROXMOX_URL, TOKEN_NAME, TOKEN_VALUE, NODE_NAME, PROMETHEUS_URL

# Silenciar avisos de certificados TLS autofirmados de Proxmox
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# =================================================================
# BLOQUE DE PARÁMETROS Y CONSTANTES (PLANO DE CONTROL REACTIVO)
# =================================================================
# 1. Identificadores de los contenedores LXC en Proxmox
LXC_PRIMARIO = "101"
LXC_REFUERZO = "102"
LXC_CONTINGENCIA = "103"
NODOS_CLUSTER = [LXC_PRIMARIO, LXC_REFUERZO, LXC_CONTINGENCIA]

# 2. Umbrales críticos de decisión REACTIVA (Basados en CPU Real %)
UMBRAL_ESCALADO_UP = 90.0               # Límite reactivo para encender nodos por saturación
UMBRAL_DESESCALADO_CONTINGENCIA = 65.0  # Umbral para apagar LXC 103
UMBRAL_DESESCALADO_REFUERZO = 40.0      # Umbral para apagar LXC 102

# 3. Temporizadores de control y seguridad (segundos)
COOLDOWN_APAGADO = 35                  # Ventana de histéresis anti-flapping
DELAY_ENTRE_ESCALADOS = 15             # Tiempo mínimo de espera entre encendidos
INTERVALO_MUESTREO = 5                 # Frecuencia de ciclo del bucle de control

# 4. Configuración de timeouts y conversión de métricas
PROMETHEUS_TIMEOUT = 2
PROXMOX_TIMEOUT = 5
PROMETHEUS_CPU_MULTIPLIER = 200        # Factor para convertir ratio en porcentaje

# =================================================================
# ESTADO INICIAL DEL CLÚSTER
# =================================================================
is_up = {LXC_PRIMARIO: True, LXC_REFUERZO: False, LXC_CONTINGENCIA: False}
last_scale_up_time = 0

def gestionar_lxc(vmid, accion):
    """Envía peticiones de cambio de estado (start/stop) a la API de Proxmox"""
    url = f"{PROXMOX_URL}/nodes/{NODE_NAME}/lxc/{vmid}/status/{accion}"
    headers = {"Authorization": f"PVEAPIToken={TOKEN_NAME}={TOKEN_VALUE}"}
    try:
        requests.post(url, headers=headers, verify=False, timeout=PROXMOX_TIMEOUT)
        print(f"!!! [REACTIVO-ACTION] -> Orden {accion.upper()} enviada al Contenedor {vmid}")
    except:
        print(f"[ERROR] API Proxmox o red inaccesible para LXC {vmid}")

def obtener_cpu_real(vmid):
    """Extrae la métrica instantánea de CPU desde el servidor de Prometheus"""
    query = f'pve_cpu_usage_ratio{{id=~"lxc/{vmid}"}} * {PROMETHEUS_CPU_MULTIPLIER}'
    try:
        r = requests.get(PROMETHEUS_URL, params={'query': query}, timeout=PROMETHEUS_TIMEOUT)
        data = r.json()['data']['result']
        val = float(data[0]['value'][1]) if data else 0.0
        return max(0.0, min(100.0, val))
    except:
        return 0.0

# --- INICIO DEL PROGRAMA PRINCIPAL ---
print("\n" + "="*70)
print("   SISTEMA DE CONTROL DE ORQUESTACIÓN REACIVA AUTOMATIZADA")
print("="*70)

while True:
    print(f"\n--- [BARRIDO DE TELEMETRÍA INSTANTÁNEA - {time.strftime('%H:%M:%S')}] ---")
    
    cpus_actuales = {}

    # Lectura síncrona del estado físico del hardware
    for vmid in NODOS_CLUSTER:
        actual = obtener_cpu_real(vmid)
        cpus_actuales[vmid] = actual
        
        estado_nodo = "ACTIVO" if is_up[vmid] else "INACTIVO"
        print(f" > LXC {vmid} ({estado_nodo}) -> CPU Real: {actual:6.2f}%")

    tiempo_desde_escala = time.time() - last_scale_up_time

    # =================================================================
    # LÓGICA DE ESCALADO REACTIVO (UP)
    # =================================================================
    # Escalado del Primer Nivel de Refuerzo (LXC 102)
    if cpus_actuales.get(LXC_PRIMARIO, 0) >= UMBRAL_ESCALADO_UP and not is_up[LXC_REFUERZO]:
        print(f"[Alerta Reactiva] Saturación real (>= {UMBRAL_ESCALADO_UP}%) detectada en LXC {LXC_PRIMARIO}. Activando LXC {LXC_REFUERZO}.")
        gestionar_lxc(LXC_REFUERZO, "start")
        is_up[LXC_REFUERZO] = True
        last_scale_up_time = time.time()

    # Escalado del Segundo Nivel de Contingencia (LXC 103)
    elif is_up[LXC_REFUERZO] and not is_up[LXC_CONTINGENCIA] and tiempo_desde_escala > DELAY_ENTRE_ESCALADOS:
        if cpus_actuales.get(LXC_PRIMARIO, 0) >= UMBRAL_ESCALADO_UP or cpus_actuales.get(LXC_REFUERZO, 0) >= UMBRAL_ESCALADO_UP:
            print(f"[Alerta Reactiva] Saturación persistente en clúster activo. Activando contingencia LXC {LXC_CONTINGENCIA}.")
            gestionar_lxc(LXC_CONTINGENCIA, "start")
            is_up[LXC_CONTINGENCIA] = True
            last_scale_up_time = time.time()

    # =================================================================
    # LÓGICA DE DESESCALADO REACTIVO CON HISTÉRESIS (DOWN)
    # =================================================================
    if tiempo_desde_escala > COOLDOWN_APAGADO:
        # Desescalar el nodo de contingencia (LXC 103)
        if is_up[LXC_CONTINGENCIA] and cpus_actuales[LXC_PRIMARIO] < UMBRAL_DESESCALADO_CONTINGENCIA and cpus_actuales[LXC_REFUERZO] < UMBRAL_DESESCALADO_CONTINGENCIA:
            print(f"[-] Estabilización de carga detectada en nodos base. Retirando LXC {LXC_CONTINGENCIA}.")
            gestionar_lxc(LXC_CONTINGENCIA, "stop")
            is_up[LXC_CONTINGENCIA] = False
            last_scale_up_time = time.time()
            
        # Desescalar el nodo de refuerzo (LXC 102) retornando al estado mononodo
        elif is_up[LXC_REFUERZO] and not is_up[LXC_CONTINGENCIA] and cpus_actuales[LXC_PRIMARIO] < UMBRAL_DESESCALADO_REFUERZO:
            print(f"[-] Tráfico en niveles mínimos de confort. Retornando a nodo basal. Apagando LXC {LXC_REFUERZO}.")
            gestionar_lxc(LXC_REFUERZO, "stop")
            is_up[LXC_REFUERZO] = False
            last_scale_up_time = time.time()

    time.sleep(INTERVALO_MUESTREO)