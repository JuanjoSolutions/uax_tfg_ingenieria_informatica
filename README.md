# Sistema de monitorización de entorno virtualizado y escalado predictivo con IA en entornos con recursos limitados

Este repositorio contiene el plano de control y las herramientas de simulación desarrolladas para el Trabajo Fin de Grado en Ingeniería Informática (Universidad Alfonso X el Sabio, junio 2026). 
El sistema combina telemetría síncrona en tiempo real con algoritmos de extrapolación matemática para gestionar la elasticidad de un clúster de contenedores ligeros (LXC) sobre Proxmox VE y un entorno de virtualización anidada.

## 📊 Arquitectura del Plano de Control e Infraestructura

El ecosistema se distribuye en una topología anidada donde se desacoplan el plano de datos y el plano de control a través de puertos y servicios específicos:

* **LXC 100 (Prometheus/Grafana):** Centraliza la telemetría realizando raspados (*scraping*) en el puerto `TCP 9100`.
* **LXC 101/102/103 (Nodos de aplicación Flask):** Alojan el microservicio elástico (Puerto `TCP 5000`) y el exportador de métricas de hardware (Puerto `TCP 9100`).
* **LXC 104 (Supervisor y Control):** Aloja los scripts de automatización e inyección de tráfico.

---

## 🛠️ Desglose de los Componentes (Scripts)

El repositorio se compone de los siguientes scripts principales, parametrizados mediante constantes globales en sus cabeceras para garantizar la mantenibilidad y escalabilidad del software:

### 1. `motor_ia.py` (Plano de Control Proactivo)
* **Función:** Es el núcleo algorítmico del proyecto. Implementa un modelo de regresión lineal por Mínimos Cuadrados Ordinarios (OLS) que opera sobre una ventana elástica móvil ($N=5$). 
* **Mecanismo:** Extrae las métricas de la API de Prometheus (`TCP 9090`) y extrapola la tendencia al instante futuro $T+1$. Si proyecta saturación, interactúa con la API REST de Proxmox VE (`TCP 8006`) para encender anticipadamente los nodos de refuerzo, absorbiendo el *Software Boot Lag*. Incorpora reglas de histéresis y un escudo *anti-flapping* de 35 segundos.

### 2. `motor_escalado_reactivo.py` (Plano de Control Reactivo)
* **Función:** Actúa como escenario de control automatizado básico para la discusión comparativa de la memoria.
* **Mecanismo:** Monitorea de forma continua la ocupación de vCPU instantánea. A diferencia del modelo proactivo, toma decisiones basándose estrictamente en umbrales físicos fijos (conmutación ascendente si la CPU real es `> 90.0%`), evidenciando la vulnerabilidad del sistema ante el tiempo muerto de arranque de los contenedores si el tráfico es estocástico.

### 3. `simulador_carga.py` (Coreógrafo de Inyección Concurrente)
* **Función:** Herramienta de generación de estrés sintético estructurado en 6 fases deterministas de carga.
* **Mecanismo:** Administra un pool de ejecución asíncrono basado en hilos independientes (`ThreadPoolExecutor` con un techo de 500 hilos concurrentes). Emplea un cerrojo de exclusión mutua (`threading.Lock`) para asegurar la atomicidad en el conteo de transacciones descartadas por *timeout* y vuelca los resultados en Prometheus mediante *Gauges*.

### 4. `config.py` (Variables de Entorno y Credenciales)
* **Función:** Centraliza la configuración global del entorno de producción.
* **Mecanismo:** Almacena los endpoints del servidor Prometheus, las URLs del hipervisor, los identificadores de los contenedores (`VMID`) y los tokens de autenticación segura del API Token de Proxmox.

---

