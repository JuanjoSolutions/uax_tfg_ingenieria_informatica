import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# Datos de Proxmox
PROXMOX_URL = "https://192.168.1.110:8006/api2/json"
TOKEN_NAME = "root@pam!motor-ia-control"
TOKEN_VALUE = "150b1d04-8f4d-4c38-b984-002dc4634b5a"
NODE_NAME = "proxmox-tfg"

# URLs de Contenedores de Aplicación
NODOS_APP = {
    "101": "http://192.168.1.101/procesar",
    "102": "http://192.168.1.102/procesar",
    "103": "http://192.168.1.103/procesar"
}

# Prometheus
PROMETHEUS_URL = "http://192.168.1.100:9090/api/v1/query"
