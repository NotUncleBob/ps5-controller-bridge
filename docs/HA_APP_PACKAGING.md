# Empaquetado de PS5 Connect para Home Assistant Apps

Estado al 15 de diciembre de 2026: repositorio reconocible por Supervisor, sin app instalable todavía. La integración de Home Assistant se distribuye por un canal separado; esta carpeta describe exclusivamente la app de host.

## Estructura y responsabilidades

El archivo repository.yaml de la raíz declara el repositorio. Cuando el servicio de host esté listo, su carpeta ps5_connect contendrá config.yaml, Dockerfile, build.yaml, run.sh y DOCS.md. El nombre de esa carpeta y el slug del manifiesto serán ps5_connect. La integración conservará el dominio ps5_connect en custom_components; el slug de la app y el dominio no comparten almacenamiento.

La app manejará hardware Bluetooth y USB, Remote Play, energía, trabajos y diagnóstico. El coordinador de la integración manejará AVA1, perfiles, biblioteca y panel. El asistente invocará los trabajos de la app con estados explícitos. Las rutas de consola que dependen del loader se integrarán solamente desde una versión probada y con procedencia documentada; no se duplicará su implementación.

## Manifiesto previsto

- Nombre visible: PS5 Connect.
- Arquitecturas iniciales: aarch64 y amd64, como la app PS5 Control 1.1.14.
- Inicio automático, ingress y descubrimiento con el dominio ps5_connect.
- Acceso de red y permisos de Bluetooth/USB/DBus limitados a lo que las pruebas reales requieran. PS5 Control hoy usa host_network, host_dbus, NET_ADMIN, NET_RAW, usb, udev y AppArmor deshabilitado; cada permiso se evaluará para la nueva app antes de publicarla.
- Datos persistentes bajo el nuevo slug. Ninguna migración debe borrar la configuración anterior.

No se crea config.yaml hasta que exista una imagen capaz de iniciar un servicio real y superar su health check. Un manifiesto instalable sin runtime publicaría una app que el usuario no puede usar.

## Construcción y publicación

La app 1.1.14 de PS5 Control construye rp/Chiaki en el dispositivo al instalar. Para la distribución pública de PS5 Connect se prepararán imágenes multi-arquitectura en CI, con versiones inmutables, pruebas y avisos de componentes. Así la instalación no necesita compilar dependencias grandes en el Home Assistant del usuario. El campo image de config.yaml se agregará solo después de tener una imagen publicada y comprobada para ambas arquitecturas.

El repositorio todavía no tiene remoto. La URL en repository.yaml, las referencias de documentación y el registro de contenedores se fijarán cuando se decida la cuenta y visibilidad del repositorio. Cambiar esa URL después cambia el identificador que Supervisor asigna a la app.

## Migración y aceptación

En esta instancia, PS5 Control y PS5Upload ya se desinstalaron después de validar sus respaldos. PS5 Connect se instalará como app nueva cuando exista un runtime funcional; no se presume coexistencia con las apps anteriores. El nuevo slug tendrá almacenamiento propio. Antes de importar credenciales o perfiles desde el respaldo, el asistente debe validar su formato y la compatibilidad de identidades. No se eliminan los respaldos automáticamente.

Puertas antes de instalar en HA:

1. Dockerfile y arranque de servicio funcionales, sin rutas faltantes.
2. Permisos mínimos y acceso USB/Bluetooth comprobados en HAOS.
3. Integración y app negocian la misma versión de API.
4. Pruebas de instalación limpia, reinicio, ingress y restauración desde los respaldos verificados de las apps anteriores.
5. Imágenes aarch64 y amd64 construidas y verificadas; licencias y avisos de todos los componentes importados revisados.

Referencias oficiales: https://contributors.home-assistant.io/apps/guides/repository/ y https://contributors.home-assistant.io/apps/guides/publishing/.
