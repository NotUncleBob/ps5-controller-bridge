# PS5 Connect: integración de Home Assistant

Esta carpeta implementa una entrada nueva con dominio ps5_connect. No migra ni elimina entradas o datos de otras integraciones.

## Procedencia

Los módulos ava_client.py, ava_wire.py, ava_crypto.py, covers.py, profiles.py y media_player.py proceden del árbol de trabajo de C:/Users/ewood/projects/ha-ps5upload observado el 15 de diciembre de 2026, con HEAD 330ab3a y cambios locales pendientes. El panel de esa fuente se adaptó a ps5-connect-panel.js. Antes de publicar, fijar una revisión reproducible y resolver los avisos y licencias señalados por PUBLISHING.md del origen.

`ps5upload_start.py` implementa el arranque limitado al ELF oficial de PS5Upload desde la última release estable. Se ejecuta solo después de que el usuario confirma que la consola ya está liberada, y de nuevo durante la prueba de encendido de esa ruta si el ayudante no responde. No ofrece envío de archivos o ELF arbitrarios.

## Estado de instalación

La integración 0.3.34 registra sus servicios también al preparar cada entrada, conserva el registro mientras haya otras consolas activas y trata el emparejamiento pendiente como un estado normal del asistente. El estado del asistente se recarga junto con la entrada de opciones, sin listeners duplicados. El paquete YAML se genera desde las entidades registradas, se recarga al cambiar y no reemplaza modificaciones locales. El panel muestra el error devuelto por Home Assistant al guardar o cargar configuración. Al guardar el mando por USB, el asistente pasa directamente a la verificación Bluetooth; una identidad obtenida por USB sin el registro de enlace de la PS5 se muestra como incompleta, y el alta no se completa hasta verificar un perfil completo. El envío de botones Bluetooth no consulta DDP; el sensor de estado conserva su sondeo DDP independiente. La app `local_ps5_connect` 0.3.24 está activa. El mando visual y el envío de botones siguen pendientes de validación con hardware real.

## Desinstalación

En **Ajustes → Dispositivos y servicios → PS5 Connect**, eliminar una entrada activa la limpieza permanente. Deshabilitarla, recargarla o reiniciar Home Assistant conserva los datos.

- Cada consola pierde su selección de enchufe, sus copias privadas del asistente, sus juegos recientes, sus tarjetas y sus entidades. Se solicita a Recorder que purgue el historial de las entidades propias. El enchufe y las integraciones de terceros se conservan.
- Al quitar la última consola se eliminan también el recurso JavaScript, las carátulas, los registros huérfanos de PS5 Connect, las copias privadas anteriores y los archivos distribuidos de la integración. El Supervisor desinstala `local_ps5_connect` junto con sus identidades, credenciales y catálogo. Una app asociada a otra consola requiere revisión.
- Los tableros generados se eliminan con su acceso lateral. En un tablero con otros contenidos se retiran las tarjetas de PS5 Connect. El paquete `packages/ps5_connect.yaml` y sus diez entidades se retiran si coincide con la versión distribuida. Si fue modificado o falla un paso, Home Assistant muestra un aviso.
- Cada navegador que cargue esta versión puede retirar los datos antiguos de ese origen. Los recientes pasan al almacenamiento privado de la entrada por usuario de Home Assistant. Un navegador que permanezca desconectado con la versión anterior queda fuera del alcance del servidor.

Para volver a instalar tras eliminar la última entrada, vuelve a copiar el componente, instala la app y reinicia Core. Los respaldos generales de Home Assistant, las copias de despliegue en `/backup`, las fuentes locales de la app en `/addons` y los registros del sistema tienen un ciclo independiente.

Cuando Home Assistant conserva una identidad de `ps5-bt-lab`, el asistente ofrece importarla explícitamente desde el montaje de solo lectura de la app local. La copia se valida y el original permanece intacto; después se verifica Bluetooth con el mando físico apagado.

La instalación nueva debe verificar en HAOS: entrada AVA1, catálogo, perfiles, portadas, mando, Uso a distancia, encendido real desde apagado y arranque tras un corte de luz. No se deben borrar respaldos de instalaciones anteriores durante esa verificación.

Las portadas nuevas usarán /config/www/ps5_connect. La carpeta previa /config/www/ps5 no se toca ni se borra.

La app, la integración y el paquete de automatizaciones se instalaron desde este árbol de desarrollo el 15 de diciembre de 2026. Se conservaron respaldos en `/backup` de HAOS.
