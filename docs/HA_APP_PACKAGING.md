# Empaquetado de PS5 Connect para Home Assistant Apps

Estado al 15 de diciembre de 2026: hay una app de desarrollo con config.yaml, Dockerfile, run.sh y un servicio de salud/estado DDP. Sus cinco pruebas offline pasan. Todavía no se construyó ni instaló en HAOS y no reemplaza el producto final de control.

## Estructura

La raíz contiene repository.yaml. La carpeta ps5_connect incluye config.yaml, Dockerfile, run.sh, DOCS.md y host/. El slug de la app es ps5_connect; la integración en custom_components usa el mismo dominio visible, pero conserva su propio ciclo de instalación y almacenamiento.

Dockerfile usa una base multi-arquitectura fija de Home Assistant. No hay build.yaml: la guía actual lo marca obsoleto y Supervisor 2026.04 dejó de entregar BUILD_FROM por defecto. Esta app se construye localmente mientras no exista una imagen de CI publicada.

## Capacidades y permisos de esta versión

El servicio ofrece GET /health, GET /api/state y GET /api/discover. Usa DDP en la LAN y una UI mínima por ingress. El manifiesto pide host_network para difusión DDP ; el puerto de ingress usa la API básica de la app. No pide USB, DBus, NET_ADMIN, NET_RAW ni AppArmor deshabilitado. No implementa energía, Remote Play, Bluetooth, loader ni asistente. La API interna solo escucha en 127.0.0.1:8724.

El archivo de opciones contiene únicamente console_ip, que puede quedar vacío. El servicio se mantiene sano sin consola configurada y devuelve not_configured. Sin respuesta DDP se muestra unknown; ese dato no prueba apagado físico.

## Instalación de desarrollo y publicación

En esta instancia, PS5 Control y PS5Upload se desinstalaron después de validar sus respaldos. La nueva app se probará primero como servicio de lectura. Para presentar PS5 Connect como reemplazo completo faltan el asistente, un servicio propio de energía, integración del mando y la coordinación con AVA1. Los respaldos anteriores no se eliminan automáticamente.

Antes de una publicación estable se requieren una imagen aarch64 y otra amd64 construidas y verificadas en CI, pruebas de HAOS (arranque, ingress, reinicio y API), matriz de procedencia y licencias, y un panel que represente solo capacidades realmente disponibles. La integración de Marketplace se distribuye desde un repositorio separado.

Referencias oficiales: https://contributors.home-assistant.io/apps/reference/configuration/ y https://contributors.home-assistant.io/apps/guides/dockerfile/.
