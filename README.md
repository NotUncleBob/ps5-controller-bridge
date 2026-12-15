# PS5 Connect

PS5 Connect reúne en un repositorio de desarrollo la app de Home Assistant, una integración AVA1 para PS5Upload y la base de `ps5-controller-bridge`. El [diseño de la fusión](docs/PS5_CONNECT_DESIGN.md) describe la experiencia buscada; esta versión aún no completa ese flujo.

## Estado comprobado · 15 de diciembre de 2026

| Componente | Disponible ahora | Comprobación |
| --- | --- | --- |
| App de Home Assistant `local_ps5_connect` | Descubrimiento y estado DDP de una PS5 de la LAN; página de diagnóstico por ingress | Instalada en HAOS, servicio iniciado y consola detectada como encendida |
| Integración `ps5_connect` | Conexión AVA1 a un ayudante PS5Upload ya activo, perfiles, catálogo, entidades y panel | Entrada cargada, 4 perfiles leídos, 92 títulos y 92 carátulas |
| Panel PS5 Connect | Biblioteca, aplicación en ejecución, usuarios, PIN de Uso a distancia y elecciones de perfil, título y enchufe | Registrado en la barra lateral; recursos JS servidos por Home Assistant; servicio de preferencias activo |
| Mando visual | Código local de cuatro botones y vista previa del DualSense | Vista previa probada en móvil; los botones en vivo están deshabilitados |

La app de host informa `on`, `rest` o `unknown` según DDP. `unknown` significa que no hubo una respuesta concluyente; no demuestra un apagado físico. El botón **Encender**, el control Bluetooth en vivo y el asistente completo de instalación siguen pendientes. La entrada AVA1 actual necesita que el ayudante de la consola ya esté disponible; esta versión no lo instala.

## Estructura

- [`ps5_connect/`](ps5_connect/) contiene la app de HAOS y su servicio DDP.
- [`custom_components/ps5_connect/`](custom_components/ps5_connect/) contiene la integración, el panel y los servicios AVA1.
- [`ps5_connect/ui/`](ps5_connect/ui/) contiene la fuente sincronizable del mando visual.
- [`experimental/`](experimental/) y el código C++ conservan la base de `ps5-controller-bridge`. Sus [pruebas](tests/README.md), [guía del relay](docs/UPSTREAM_RELAY.md), [perfil](docs/PROFILES.md) y [resultados DS4](docs/DS4_FINDINGS.md) siguen documentados por separado.

La [procedencia del código incorporado](docs/SOURCE_PROVENANCE.md) registra revisiones y hashes de las fuentes. La integración nueva no migra entradas de las integraciones anteriores.

## Prueba de desarrollo en Home Assistant OS

1. Coloca `ps5_connect/` en la carpeta de apps locales de Home Assistant. En la instancia de desarrollo se presentó como `local_ps5_connect`; el Supervisor detectó `repository.yaml` y construyó la app localmente.
2. Instala e inicia la app desde **Ajustes → Apps**. Su opción `console_ip` admite la IPv4 privada de la consola; también puede quedar vacía para usar solo el descubrimiento.
3. Coloca `custom_components/ps5_connect/` en la carpeta `custom_components` de Home Assistant y reinicia Core. Agrega **PS5 Connect** en **Ajustes → Dispositivos y servicios** cuando el ayudante AVA1 de la consola ya responda. El flujo solicita la dirección de la consola y, si la sesión lo requiere, el código de emparejamiento mostrado allí.
4. Verifica las entidades de reproducción y títulos, y abre el panel **PS5 Connect** de la barra lateral. La app de host y la integración son instalaciones distintas durante esta etapa de desarrollo.

Para comprobar el árbol local sin instalar dependencias de ejecución en el equipo de desarrollo:

```sh
python -B -m unittest discover -s tests/ps5_connect -q
python -B -m unittest discover -s ps5_connect/host/tests -q
python -B ps5_connect/ui/sync_assets.py --check
node --check custom_components/ps5_connect/ps5-connect-panel.js
```

Las rutas de instalación, el empaquetado de imágenes y los requisitos para una publicación están en [HA_APP_PACKAGING.md](docs/HA_APP_PACKAGING.md). La [documentación oficial de Apps](https://contributors.home-assistant.io/apps/guides/repository/) explica cómo Home Assistant descubre un repositorio de apps; la [documentación de Marketplace](https://contributors.home-assistant.io/marketplace/guides/integrations/) cubre la distribución de integraciones.

## Pendiente antes de presentarlo como reemplazo

Faltan el flujo completo de configuración, el encendido independiente de la integración anterior, el control Bluetooth en vivo y una prueba de encendido después de apagar la consola. La pestaña Configuración ya valida y guarda perfil, aplicación y enchufe sin escaneo manual de títulos; todavía falta conectar esas elecciones con la secuencia de encendido. El [plan de diseño](docs/PS5_CONNECT_DESIGN.md) mantiene la lista de pasos de la experiencia final.

## Créditos y licencia

El historial y la licencia MIT de la base `ps5-controller-bridge` se conservan en este repositorio. Esa base incorpora trabajo de [eddeeh/dualsense-ps5-mitm](https://github.com/eddeeh/dualsense-ps5-mitm). Los módulos adaptados de PS5Upload y del proyecto de Home Assistant tienen procedencia propia; antes de publicar hay que resolver sus avisos y licencias según [SOURCE_PROVENANCE.md](docs/SOURCE_PROVENANCE.md).
