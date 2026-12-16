# Empaquetado de PS5 Connect para Home Assistant

Al 16 de diciembre de 2026, la app 0.3.29 y la integración 0.3.39 están instaladas **como desarrollo local** en HAOS. Core 2026.12.2 y la app están activos; `/api/state` responde 200. El envío de botones Bluetooth no consulta DDP; el sondeo DDP del sensor es independiente. Para abrir YouTube, los comparadores aceptan las firmas Y2JB y YouTube estándar en la fila y en la biblioteca; sin escaneo, la biblioteca exige también el nombre OCR exacto. El build pasó las pruebas C, las imágenes y las pruebas Python del host; falta confirmar el inicio en la consola real. La prueba unitaria de limpieza de la integración quedó añadida pero no se ejecutó: el terminal SSH bloquea acceso al contenedor Core.

La [limpieza permanente](../custom_components/ps5_connect/README.md#desinstalación) se activa al eliminar la entrada. En este despliegue se verificó que el reinicio conserva los datos. El paquete YAML se restaura desde la plantilla incluida con la integración y lleva una huella de contenido para que la limpieza reconozca la copia generada y conserve las modificaciones locales.

## Estructura actual

La raíz contiene `repository.yaml`. La carpeta `ps5_connect/` tiene `config.yaml`, `Dockerfile`, `run.sh`, `DOCS.md`, traducciones y `host/`. Su slug local es `local_ps5_connect`. La integración está en `custom_components/ps5_connect/` y tiene un ciclo de instalación y almacenamiento propio. El mando visual fuente vive en `ps5_connect/ui/` y se sincroniza con los recursos estáticos de la integración.

La app ofrece `GET /health`, `GET /api/state`, `GET /api/discover` y un diagnóstico por ingress. Su API interna escucha en `127.0.0.1:8724`. `host_network` permite la difusión DDP. El manifiesto no pide USB, DBus, `NET_ADMIN`, `NET_RAW` ni deshabilitar AppArmor. La opción `console_ip` puede estar vacía; entonces responde `not_configured`. Si no hay respuesta DDP muestra `unknown`, sin inferir que la consola está físicamente apagada.

La instalación local se hizo colocando la app en el área local que esta instancia expone como `/addons/ps5_connect`, recargando el store del Supervisor e instalando `local_ps5_connect`. La integración se colocó en `/config/custom_components/ps5_connect`; Core se reinició antes del alta de su entrada. El ayudante AVA1 ya estaba activo en la consola. Este procedimiento no constituye todavía una distribución de versiones.

## Canales de publicación

| Pieza | Canal previsto | Preparación pendiente |
| --- | --- | --- |
| App de HAOS | Repositorio de Apps bajo **Ajustes → Apps** | Imagen publicada para `aarch64` y `amd64`, CI de build, pruebas de arranque, ingress y actualización |
| Integración | **Marketplace** de Home Assistant | Repositorio propio de la integración, `hacs.json`, `issue_tracker` en `manifest.json`, release versionado, validación y pruebas |

[Home Assistant indica](https://contributors.home-assistant.io/apps/guides/repository/) que un repositorio de Apps lleva `repository.yaml` en la raíz y una carpeta por app. Sin `image` en `config.yaml`, el Supervisor construye localmente el `Dockerfile`; para publicar, la [guía de Apps](https://contributors.home-assistant.io/apps/how-apps-work/) recomienda distribuir imágenes ya construidas. La app de desarrollo usa una base multi arquitectura fija y no tiene `build.yaml`.

El [Marketplace](https://www.home-assistant.io/integrations/marketplace) instala integraciones en `custom_components`, pero no instala Apps de HAOS. Sus [reglas de estructura](https://contributors.home-assistant.io/marketplace/reference/repository-structure/) exigen una integración por repositorio y rechazan un repositorio que contenga Apps. Por eso, al publicar, la integración se extraerá a un repositorio propio; el monorepositorio actual puede seguir como fuente de desarrollo y como base del repositorio de Apps.

El [archivo `hacs.json`](https://contributors.home-assistant.io/marketplace/reference/hacs-json/) es obligatorio en la raíz del repositorio de Marketplace. La [guía de integraciones personalizadas](https://contributors.home-assistant.io/marketplace/guides/integrations/) pide `version` e `issue_tracker` en el manifiesto, una traducción inglesa completa y recomienda comprobar `hassfest` y HACS Action en CI. El manifiesto actual ya tiene `version`, pero todavía no tiene `issue_tracker`; tampoco hay `hacs.json` en la raíz de este árbol de desarrollo. No se debe anunciar este árbol como instalable en Marketplace aún.

## Validación para una versión publicable

- Probar la app en `aarch64` y `amd64`, con arranque, reinicio, opciones, ingress, descubrimiento y consola ausente.
- Probar la integración con la versión mínima de Home Assistant declarada, alta AVA1, reconexión, catálogo parcial, perfiles ambiguos, carátulas y actualización.
- Verificar la procedencia y los avisos de todos los módulos adaptados. La [tabla de procedencia](SOURCE_PROVENANCE.md) registra el árbol importado; las fuentes `ha-ps5upload` y `rp-ps5-homeassistant` no tenían un `LICENSE` raíz en ese corte. La licencia MIT de la base no resuelve automáticamente la de cada fuente incorporada.
- Entregar solo capacidades conectadas y probadas. El encendido independiente, el asistente completo y el control Bluetooth en vivo siguen pendientes en esta versión.

Los respaldos de las instalaciones anteriores se conservan fuera de este repositorio y no forman parte de la distribución.
