# PS5 Connect: integración de Home Assistant

Esta carpeta implementa una entrada nueva con dominio ps5_connect. No migra ni elimina entradas o datos de otras integraciones.

## Procedencia

Los módulos ava_client.py, ava_wire.py, ava_crypto.py, covers.py, profiles.py y media_player.py proceden del árbol de trabajo de C:/Users/ewood/projects/ha-ps5upload observado el 15 de diciembre de 2026, con HEAD 330ab3a y cambios locales pendientes. El panel de esa fuente se adaptó a ps5-connect-panel.js. Antes de publicar, fijar una revisión reproducible y resolver los avisos y licencias señalados por PUBLISHING.md del origen.

`ps5upload_start.py` implementa el arranque limitado al ELF oficial de PS5Upload desde la última release estable. Se ejecuta solo después de que el usuario confirma que la consola ya está liberada, y de nuevo durante la prueba de encendido de esa ruta si el ayudante no responde. No ofrece envío de archivos o ELF arbitrarios.

## Estado de instalación

La integración 0.3.10 está cargada en HAOS. La consulta inicial del asistente detectó la PS5 encendida. Falta verificar el recorrido completo. El asistente admite las rutas con y sin jailbreak: en la primera usa PS5Upload para perfiles y catálogo; en la segunda conserva el escaneo gradual por Uso a distancia y permite abrir los títulos cuya lectura fue confirmada. La app local verifica una identidad Bluetooth ya guardada y el botón Encender comprueba encendido y Uso a distancia. En la ruta liberada abre además la aplicación elegida e inicia PS5Upload. El mando visual para pulsaciones libres está pendiente de validación con hardware real.

Cuando Home Assistant conserva una identidad de `ps5-bt-lab`, el asistente ofrece importarla explícitamente desde el montaje de solo lectura de la app local. La copia se valida y el original permanece intacto; después se verifica Bluetooth con el mando físico apagado.

La instalación nueva debe verificar en HAOS: entrada AVA1, catálogo, perfiles, portadas, mando, Uso a distancia, encendido real desde apagado y arranque tras un corte de luz. No se deben borrar respaldos de instalaciones anteriores durante esa verificación.

Las portadas nuevas usarán /config/www/ps5_connect. La carpeta previa /config/www/ps5 no se toca ni se borra.

No se ejecutó ninguna instalación ni cambio en HA desde esta carpeta.
