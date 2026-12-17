# PS5 Connect app: estado y descubrimiento

Versión de desarrollo 0.3.40. Esta app ofrece estado DDP, perfiles de Uso a distancia, comprobación de una sesión guardada sin pulsar botones, escaneo gradual de títulos, encendido y pulsaciones breves mediante una identidad Bluetooth ya guardada. En el mando en vivo, el adaptador recupera su dirección original tras tres segundos sin pulsaciones o veinte segundos desde la primera pulsación; la siguiente pulsación inicia otro ciclo. Las operaciones de radio conservan un bloqueo común y restauran el adaptador al terminar. También permite archivar y restaurar identidades locales con respaldo privado. Durante el alta, la app lee por USB el identificador DS4 y, con jailbreak seleccionado, extrae de la PS5 el registro Bluetooth correspondiente mediante el probe de solo lectura. El índice escaneado de un título es una pista de navegación: la posición actual se verifica con el nombre visible y, si cambió el orden o falta la carátula, se busca por nombre en la fila y en la biblioteca. Una app desinstalada no se sustituye por la que ocupe su posición anterior; una app recién instalada sin índice también puede buscarse por el nombre visible. Para añadirla al catálogo y crear/actualizar sus entidades en Home Assistant, hay que volver a escanear la biblioteca. Al abrir YouTube en Multimedia, compara por separado los logos Y2JB y YouTube estándar en la fila y en la biblioteca: normaliza proporcionalmente los mosaicos pequeños y al tamaño de 296 px la carátula de biblioteca. Sin escaneo, la biblioteca abre YouTube solo si coincide una de las dos firmas y el nombre OCR es exacto; si falla la imagen, sigue buscando y no abre esa selección. En la fila, la ruta visual requiere una coincidencia única y el nombre exacto, y un fallo vuelve a la búsqueda independiente por nombre.

Al abrir YouTube, el registro de la app anota `route=fila|biblioteca` y `artwork=<firma>`; `PPSA01650-y2jb` identifica la primera firma Y2JB y `youtube` la firma estándar. También puede indicar `scan` u `ocr` si la selección se confirmó por otra vía.

## Captura de rechazos visuales

Cuando una acción no logra confirmar visualmente la selección, el add-on guarda el último fotograma completo de Remote Play como PNG. Desde «Open Web UI» del add-on, abre «Ver última captura de rechazo (pantalla completa)». El archivo se sirve solo por Ingress autenticado y se reemplaza de forma atómica tras otro rechazo.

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

La API privada también recibe solicitudes de registro, escaneo y activación de Uso a distancia, apertura de títulos confirmados por el escaneo, verificación y arranque Bluetooth, y archivo y restauración de identidades. La apertura coteja ID, nombre y posición con el catálogo guardado antes de enviar la orden. La acción de arranque espera una respuesta DDP, confirma Home o abre la aplicación elegida por Uso a distancia. Para abrirla busca primero en la fila Multimedia con R1 y, si no aparece allí, en Juegos. También puede descartar un aviso de recuperación tras un corte de luz. Esas operaciones se validan en el servicio; la interfaz no recibe claves.

La búsqueda usa una consulta DDP de difusión. La app usa `host_network` para recibir respuestas en la LAN; el puerto de ingress se obtiene mediante la API básica de la propia app. Para la sesión Bluetooth necesita `host_dbus`, `NET_ADMIN`, `NET_RAW` y acceso HCI a `hci0`. El runtime aplica un límite de sesiones y un watchdog para devolver el adaptador a BlueZ.

## Estado del producto

La integración `custom_components/ps5_connect` usa esta API local para el estado, los perfiles, la biblioteca y el encendido. La lectura de un DualShock 4 por USB se comprobó en HAOS.

## Preparar un DualShock 4

Conecta un único DualShock 4 emparejado con tu consola al equipo de Home Assistant con un cable USB de datos. El paso Mando lee el identificador USB y, si elegiste jailbreak, busca el registro Bluetooth del mismo mando en la PS5. La app inicia elfldr por la ruta de bootstrap cuando hace falta y envía un probe de solo lectura. Mantén el mando conectado hasta que esta lectura termine; después puedes desconectarlo y apagar el mando físico para verificar Bluetooth.

Si elfldr no puede iniciarse por bootstrap, el asistente ofrece Payload Manager con una confirmación explícita. Al aceptarla, la app carga elfldr v0.28 en una carpeta temporal, la elimina y comprueba que ya no esté allí. El probe devuelve solo el registro del mando elegido; no escribe en el registro Bluetooth de la PS5. Si elegiste no usar jailbreak, la lectura por USB prepara el identificador y debes importar una identidad completa para poder verificar Bluetooth.

El asistente no avanza de la conexión USB cuando falta el registro Bluetooth requerido para la ruta con jailbreak. Si falla la lectura, deja el mando conectado, corrige el estado de la consola o el loader y pulsa Reintentar.

La app monta la configuración de Home Assistant en `/homeassistant` con acceso de solo lectura, según la [configuración oficial de carpetas para Apps](https://contributors.home-assistant.io/apps/reference/configuration/). Si existe una identidad anterior en `/homeassistant/ps5-bt-lab/mandos/<nombre>`, el asistente puede importarla a `/data/controllers` al pulsar **Importar identidad anterior**. Valida el modelo, los reportes y el registro de consola antes de publicar la copia; nunca reemplaza una identidad con el mismo nombre ni modifica el origen. Después requiere la verificación Bluetooth habitual.

Procedencia: `ddp.py` adapta la consulta de `rp-ps5-homeassistant`, commit `4b38b6e`. Los módulos Bluetooth usados por el encendido proceden del mismo commit y se incluyen bajo `third_party/ps5ctl` con su licencia GPL-3.0.
