# PS5 Connect app: estado y descubrimiento

Versión de desarrollo 0.2.9. Esta app ofrece salud, estado DDP, descubrimiento de consolas, gestión local de perfiles de Uso a distancia y activación desde reposo con un perfil ya registrado. También permite archivar y restaurar identidades locales de mando con respaldo privado. No instala software en la consola ni envía pulsaciones Bluetooth.

## Configuración

En las opciones de la app, console_ip acepta la IPv4 privada de la PS5. Si está vacío, el estado responde not_configured. Sin respuesta DDP se informa unknown: la consola puede estar apagada, arrancando o incomunicada.

El panel de ingress muestra el estado y permite buscar consolas. La API local escucha solamente en 127.0.0.1:8724:

- GET /health
- GET /api/state
- GET /api/discover
- GET /api/rp/profiles
- GET /api/controllers

La API privada también recibe solicitudes de registro, activación desde reposo, retirada, reinicio y restauración de perfiles de Uso a distancia, y de archivo y restauración de identidades locales. Esas operaciones se validan en el servicio; la interfaz muestra los resultados sin exponer claves.

La búsqueda usa una consulta DDP de difusión. La app usa host_network para recibir respuestas en la LAN; el puerto de ingress se obtiene mediante la API básica de la propia app. No solicita acceso USB, DBus ni capacidades privilegiadas.

## Estado del producto

La integración `custom_components/ps5_connect` usa esta API local para el estado, los perfiles y la reactivación desde reposo. El encendido propio desde apagado, el mando Bluetooth en vivo y la prueba de instalación completa siguen pendientes. El estado DDP no confirma por sí solo que PS5Upload, el mando o el flujo de encendido estén listos.

Procedencia: ddp.py adapta solamente la consulta y descubrimiento de rp-ps5-homeassistant, rama wizard-ui, commit 4b38b6e. No contiene el loader ni el runtime de emulación del mando.
