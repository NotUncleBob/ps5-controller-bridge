# PS5 Connect app: estado y descubrimiento

Versión de desarrollo 0.3.23. Esta app ofrece estado DDP, perfiles de Uso a distancia, comprobación de una sesión guardada sin pulsar botones, escaneo gradual de títulos, encendido y pulsaciones breves mediante una identidad Bluetooth ya guardada. En el mando en vivo, el adaptador recupera su dirección original tras tres segundos sin pulsaciones o veinte segundos desde la primera pulsación; la siguiente pulsación inicia otro ciclo. Las operaciones de radio conservan un bloqueo común y restauran el adaptador al terminar. También permite archivar y restaurar identidades locales con respaldo privado. La integración de Home Assistant envía únicamente el ELF oficial de PS5Upload tras la confirmación de que la consola ya está liberada y vuelve a comprobar su ausencia antes de enviarlo.

## Configuración

En las opciones de la app, console_ip acepta la IPv4 privada de la PS5. Si está vacío, el estado responde not_configured. Sin respuesta DDP se informa unknown: la consola puede estar apagada, arrancando o incomunicada.

Al abrir el servicio como administrador, si la PS5 de esa dirección está encendida y aún no tiene una entrada de PS5 Connect, la app inicia el alta y abre su asistente. Si la consola ya está registrada, pulsa **PS5 encendida** para abrir su panel. Si el inicio automático falla, toca la tarjeta para reintentar o entra en **Ajustes → Dispositivos y servicios → Añadir integración**. También puedes buscar consolas en la red local.

La API local escucha solamente en 127.0.0.1:8724:

- GET /health
- GET /api/state
- GET /api/discover
- GET /api/rp/profiles
- GET /api/controllers
- GET /api/bt/status?name=...
- GET /api/rp/titles?profile=...
- GET /api/rp/scan/status?profile=...

La API privada también recibe solicitudes de registro, escaneo y activación de Uso a distancia, apertura de títulos confirmados por el escaneo, verificación y arranque Bluetooth, y archivo y restauración de identidades. La apertura coteja ID, nombre y posición con el catálogo guardado antes de enviar la orden. La acción de arranque espera una respuesta DDP, confirma Home o abre la aplicación elegida por Uso a distancia y puede descartar un aviso de recuperación tras un corte de luz. Esas operaciones se validan en el servicio; la interfaz no recibe claves.

La búsqueda usa una consulta DDP de difusión. La app usa `host_network` para recibir respuestas en la LAN; el puerto de ingress se obtiene mediante la API básica de la propia app. Para la sesión Bluetooth necesita `host_dbus`, `NET_ADMIN`, `NET_RAW` y acceso HCI a `hci0`. El runtime aplica un límite de sesiones y un watchdog para devolver el adaptador a BlueZ.

## Estado del producto

La integración `custom_components/ps5_connect` usa esta API local para el estado, los perfiles, la biblioteca y el encendido. La lectura de un DualShock 4 por USB se comprobó en HAOS.

## Preparar un DualShock 4

Conecta un único DualShock 4 emparejado con tu consola al equipo de Home Assistant con un cable USB de datos. El paso Mando inicia la lectura automáticamente. Si falla, revisa el cable y pulsa Reintentar. Una vez guardado el perfil puedes desconectar el mando. El asistente recuerda este paso y reutiliza el mismo perfil al volver a leer el mando.

Si solo se ha guardado el mando por USB, el asistente muestra la confirmación en Enchufe y conserva el mando elegido. El encendido desde apagado queda pendiente. Si hay un registro Bluetooth compatible, el asistente permite verificarlo. Apaga el mando físico antes de confirmar la verificación.

La app monta la configuración de Home Assistant en `/homeassistant` con acceso de solo lectura, según la [configuración oficial de carpetas para Apps](https://contributors.home-assistant.io/apps/reference/configuration/). Si existe una identidad anterior en `/homeassistant/ps5-bt-lab/mandos/<nombre>`, el asistente puede importarla a `/data/controllers` al pulsar **Importar identidad anterior**. Valida el modelo, los reportes y el registro de consola antes de publicar la copia; nunca reemplaza una identidad con el mismo nombre ni modifica el origen. Después requiere la verificación Bluetooth habitual.

Procedencia: `ddp.py` adapta la consulta de `rp-ps5-homeassistant`, commit `4b38b6e`. Los módulos Bluetooth usados por el encendido proceden del mismo commit y se incluyen bajo `third_party/ps5ctl` con su licencia GPL-3.0.
