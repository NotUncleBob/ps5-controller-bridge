# PS5 Connect: integración AVA1 inicial

Esta carpeta implementa una entrada nueva con dominio ps5_connect. No migra ni elimina entradas o datos de otras integraciones.

## Procedencia

Los módulos ava_client.py, ava_wire.py, ava_crypto.py, covers.py, profiles.py y media_player.py proceden del árbol de trabajo de C:/Users/ewood/projects/ha-ps5upload observado el 15 de diciembre de 2026, con HEAD 330ab3a y cambios locales pendientes. El panel de esa fuente se adaptó a ps5-connect-panel.js. Antes de publicar, fijar una revisión reproducible y resolver los avisos y licencias señalados por PUBLISHING.md del origen.

No se incluyeron bootstrap.py, elf_delivery.py, el envío de ELF ni las automatizaciones que lo ejecutan.

## Estado de instalación

El usuario ordenó retirar PS5 Control y PS5Upload de Home Assistant, y el agente principal informó que ya fueron retirados. Esta integración local aún no se ha instalado. No debe presentarse como reemplazo funcional mientras falten las dos dependencias siguientes:

- El config flow AVA1 exige que PS5Upload ya responda en la consola. Sin él, termina en «ayudante no disponible».
- El botón Encender del panel utiliza provisionalmente la entidad button de rp_ps5 para la misma consola. Al faltar esa entidad, queda deshabilitado.

La app autónoma de PS5 Connect debe aportar el arranque y la preparación necesarios antes de instalar y probar esta entrada como reemplazo completo. El componente DualSense de ps5_connect/ui ya se sirve como recurso local del panel. Muestra el código solo en memoria y un mando en vivo deshabilitado como vista previa; todavía faltan el servicio Bluetooth y el asistente que guardará el código.

Cuando esas dependencias estén resueltas, la instalación nueva debe verificar: entrada AVA1, catálogo completo, perfiles, portadas, ejecución de títulos, controles y un arranque real desde apagado. No se deben borrar los respaldos de las instalaciones anteriores durante esa verificación.

Las portadas nuevas usarán /config/www/ps5_connect. La carpeta previa /config/www/ps5 no se toca ni se borra.

No se ejecutó ninguna instalación ni cambio en HA desde esta carpeta.
