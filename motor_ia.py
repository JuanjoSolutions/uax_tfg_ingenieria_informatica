import requests
import time
import numpy as np
from sklearn.linear_model import LinearRegression
import urllib3
from config import PROXMOX_URL, TOKEN_NAME, TOKEN_VALUE, NODE_NAME, PROMETHEUS_URL

# Silenciar avisos de certificados TLS autofirmados de Proxmox
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# =================================================================
# BLOQUE DE PARÁMETROS Y CONSTANTES (PLANO DE CONTROL)
# =================================================================
# 1. Identificadores de los contenedores LXC en Proxmox
LXC_PRIMARIO = "101"
LXC_REFUERZO = "102"
LXC_CONTINGENCIA = "103"
NODOS_CLUSTER = [LXC_PRIMARIO, LXC_REFUERZO, LXC_CONTINGENCIA]

# 2. Umbrales críticos de decisión para el escalado (%CPU)
UMBRAL_ESCALADO_UP = 83.0               # Límite predictivo para encender nodos
UMBRAL_DESESCALADO_CONTINGENCIA = 65.0  # Umbral para apagar LXC 103
UMBRAL_DESESCALADO_REFUERZO = 40.0      # Umbral para apagar LXC 102

# 3. Temporizadores de control y seguridad (segundos)
COOLDOWN_APAGADO = 35                  # Ventana de histéresis anti-flapping
DELAY_ENTRE_ESCALADOS = 15             # Tiempo mínimo de espera entre encendidos
INTERVALO_MUESTREO = 5                 # Frecuencia de ciclo del bucle de control

# 4. Configuración del modelo predictivo y filtros de red
VENTANA_HISTORICA_N = 5                # Tamaño de la ventana deslizante
MIN_PUNTOS_REGRESION = 3               # Mínimo de muestras para entrenar la recta
MIN_CPU_ACTIVIDAD = 2.0                # CPU mínima para considerar un nodo despierto

# 5. Tiempos límite de peticiones (Timeouts) y conversión
PROMETHEUS_TIMEOUT = 2
PROXMOX_TIMEOUT = 5
PROMETHEUS_CPU_MULTIPLIER = 200        # Factor conversión por hard limit 0.5vCPU

# =================================================================
# ESTADO INICIAL DEL CLÚSTER
# =================================================================
is_up = {LXC_PRIMARIO: True, LXC_REFUERZO: False, LXC_CONTINGENCIA: False}
historicos_unicos = {LXC_PRIMARIO: [], LXC_REFUERZO: [], LXC_CONTINGENCIA: []}
last_scale_up_time = 0

def gestionar_lxc(vmid, accion):
    """Envía peticiones de cambio de estado (start/stop) a la API de Proxmox"""
    url = f"{PROXMOX_URL}/nodes/{NODE_NAME}/lxc/{vmid}/status/{accion}"
    headers = {"Authorization": f"PVEAPIToken={TOKEN_NAME}={TOKEN_VALUE}"}
    try:
        requests.post(url, headers=headers, verify=False, timeout=PROXMOX_TIMEOUT)
        print(f"!!! [IA-ACTION] -> Orden {accion.upper()} enviada al Contenedor {vmid}")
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
print("   MOTOR IA: REGRESIÓN DE ALTA PRECISIÓN (FILTRO DE ESCALÓN)")
print("="*70)

while True:
    print(f"\n--- [ANÁLISIS DE TELEMETRÍA FILTRADA - {time.strftime('%H:%M:%S')}] ---")
    
    predicciones = {}
    cpus_actuales = {}

    for vmid in NODOS_CLUSTER:
        actual = obtener_cpu_real(vmid)
        cpus_actuales[vmid] = actual
        
        if is_up[vmid] or actual > MIN_CPU_ACTIVIDAD:
            # FILTRO CRÍTICO: Evitamos registrar métricas repetidas causadas por el lag de Prometheus
            historial = historicos_unicos[vmid]
            if not historial or actual != historial[-1]:
                historial.append(actual)
                if len(historial) > VENTANA_HISTORICA_N:
                    historial.pop(0)
            
            # Inferencia matemática si la ventana contiene suficientes puntos de cambio
            if len(historial) >= MIN_PUNTOS_REGRESION:
                X = np.array(range(len(historial))).reshape(-1, 1)
                y = np.array(historial)
                modelo = LinearRegression().fit(X, y)
                
                # Proyección lineal hacia el siguiente paso temporal (T+1)
                pred = modelo.predict(np.array([[len(historial)]]))[0]
                pred = max(0.0, min(100.0, pred))
                predicciones[vmid] = pred
                
                print(f" > LXC {vmid} -> CPU Real: {actual:6.2f}% | Puntos de cambio: {len(historial)}/{VENTANA_HISTORICA_N} | Pred T+1: {pred:6.2f}%")
            else:
                predicciones[vmid] = actual
                print(f" > LXC {vmid} -> CPU Real: {actual:6.2f}% | Sincronizando rampa de datos...")

    tiempo_desde_escala = time.time() - last_scale_up_time

    # =================================================================
    # LÓGICA DE ESCALADO PROACTIVO (UP)
    # =================================================================
    if predicciones.get(LXC_PRIMARIO, 0) >= UMBRAL_ESCALADO_UP and not is_up[LXC_REFUERZO]:
        print(f"[IA Alerta] Tendencia crítica detectada en LXC {LXC_PRIMARIO}. Desplegando refuerzo LXC {LXC_REFUERZO}.")
        gestionar_lxc(LXC_REFUERZO, "start")
        is_up[LXC_REFUERZO] = True
        last_scale_up_time = time.time()

    elif is_up[LXC_REFUERZO] and not is_up[LXC_CONTINGENCIA] and tiempo_desde_escala > DELAY_ENTRE_ESCALADOS:
        if predicciones.get(LXC_PRIMARIO, 0) >= UMBRAL_ESCALADO_UP or predicciones.get(LXC_REFUERZO, 0) >= UMBRAL_ESCALADO_UP:
            print(f"[IA Alerta] Capacidad dual insuficiente. Desplegando contingencia LXC {LXC_CONTINGENCIA}.")
            gestionar_lxc(LXC_CONTINGENCIA, "start")
            is_up[LXC_CONTINGENCIA] = True
            last_scale_up_time = time.time()

    # =================================================================
    # LÓGICA DE DESESCALADO PROACTIVO (DOWN)
    # =================================================================
    if tiempo_desde_escala > COOLDOWN_APAGADO:
        if is_up[LXC_CONTINGENCIA] and cpus_actuales[LXC_PRIMARIO] < UMBRAL_DESESCALADO_CONTINGENCIA and cpus_actuales[LXC_REFUERZO] < UMBRAL_DESESCALADO_CONTINGENCIA:
            print(f"[-] Estabilización del tráfico confirmada. Retirando LXC {LXC_CONTINGENCIA}.")
            gestionar_lxc(LXC_CONTINGENCIA, "stop")
            is_up[LXC_CONTINGENCIA] = False
            last_scale_up_time = time.time()
            historicos_unicos[LXC_CONTINGENCIA] = []
            
        elif is_up[LXC_REFUERZO] and not is_up[LXC_CONTINGENCIA] and cpus_actuales[LXC_PRIMARIO] < UMBRAL_DESESCALADO_REFUERZO:
            print(f"[-] Carga en niveles basales. Retornando a nodo único. Apagando LXC {LXC_REFUERZO}.")
            gestionar_lxc(LXC_REFUERZO, "stop")
            is_up[LXC_REFUERZO] = False
            last_scale_up_time = time.time()
            historicos_unicos[LXC_REFUERZO] = []

    time.sleep(INTERVALO_MUESTREO)