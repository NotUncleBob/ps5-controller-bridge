# PS5 Connect app: estado y descubrimiento

Versión de desarrollo 0.1.0. Esta app ofrece únicamente salud, estado DDP y descubrimiento de consolas en la red local. No instala software en la consola ni envía pulsaciones.

## Configuración

En las opciones de la app, console_ip acepta la IPv4 privada de la PS5. Si está vacío, el estado responde not_configured. Sin respuesta DDP se informa unknown: la consola puede estar apagada, arrancando o incomunicada.

El panel de ingress muestra el estado y permite buscar consolas. La API local escucha solamente en 127.0.0.1:8724:

- GET /health
- GET /api/state
- GET /api/discover

La búsqueda usa una consulta DDP de difusión. La app usa host_network para recibir respuestas en la LAN; el puerto de ingress se obtiene mediante la API básica de la propia app. No solicita acceso USB, DBus ni capacidades privilegiadas.

## Estado del producto

La app puede arrancar como servicio de lectura, pero no es todavía la app completa descrita en el diseño. Faltan el asistente, energía, Remote Play y Bluetooth; el panel final de la integración aún no consume esta API. No se debe interpretar el estado DDP como confirmación de que PS5Upload, el mando o el flujo de encendido estén listos.

Procedencia: ddp.py adapta solamente la consulta y descubrimiento de rp-ps5-homeassistant, rama wizard-ui, commit 4b38b6e. No contiene el loader ni el runtime de emulación del mando.
