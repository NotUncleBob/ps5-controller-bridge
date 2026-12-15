# PS5 Connect

PS5 Connect reúne en un repositorio de desarrollo la app de Home Assistant, una integración AVA1 para PS5Upload y la base de `ps5-controller-bridge`. El [diseño de la fusión](docs/PS5_CONNECT_DESIGN.md) describe la experiencia buscada; esta versión aún no completa ese flujo.

## Estado comprobado · 15 de diciembre de 2026

| Componente | Disponible ahora | Comprobación |
| --- | --- | --- |
| App de Home Assistant `local_ps5_connect` | En HAOS: descubrimiento y estado DDP. En el código local: registro, retirada, reinicio y restauración de perfiles de Uso a distancia con respaldos verificados; despertar desde reposo con ese emparejamiento; inventario privado de identidades de mandos y archivo reversible al quitarlas | La versión DDP está instalada en HAOS. La imagen anterior compiló en MasterRace y pasó 18 tests; la ruta de reposo pasó ocho pruebas nuevas en memoria y la API local 15, sin prueba física ni despliegue |
| Integración `ps5_connect` | Conexión AVA1 a un ayudante PS5Upload ya activo, perfiles, catálogo, entidades y panel | Entrada cargada, 4 perfiles leídos, 92 títulos y 92 carátulas |
| Panel PS5 Connect | Biblioteca, aplicación en ejecución y un asistente local que muestra una etapa por vez para guardar equipamiento, perfil, Uso a distancia, aplicación y enchufe. Lee los perfiles antes del catálogo y carga este último al llegar a la aplicación | La versión anterior está registrada en HA. La versión local recorrió ambas rutas en un navegador móvil con datos simulados; comprobó además que el perfil sigue disponible si la lectura del catálogo no termina |
| Cliente Remote Play `rp` | Registro local de perfil con PIN y código de acceso; listado de nombres sin claves; retirada y reinicio con copia privada verificada, más restauración | Compiló en la imagen 0.2.0 y pasó sus pruebas C. Falta emparejar y conectar con una consola real |
| Mando visual | Código local de cuatro botones y vista previa del DualSense | Vista previa probada en móvil; los botones en vivo están deshabilitados |

La app de host informa `on`, `rest` o `unknown` según DDP. `unknown` significa que no hubo una respuesta concluyente; no demuestra un apagado físico. El cliente de HA espera hasta siete segundos por `/api/state`, pues una consola silenciosa puede agotar dos consultas DDP de 1,5 segundos antes de responder `unknown`. El botón **Encender** del código local puede despertar desde reposo con un perfil de Uso a distancia emparejado y espera una respuesta `on`; la etapa final también ofrece esa prueba o, si existe, el botón de inicio de PS5 Control. Tras usar este último consulta DDP durante un intervalo acotado y distingue el encendido comprobado de una solicitud sin respuesta; tampoco pulsa si la consola ya responde como encendida. El encendido propio desde apagado, el control Bluetooth en vivo y la prueba final de instalación siguen pendientes. La etapa final del asistente local indica expresamente que aún faltan esas verificaciones. La nueva gestión de identidades lista directorios privados compatibles con `ps5ctl` (`controller.json`, `record.bin`) o con el puente (`profile.json`, `bt-controller.bin`) bajo `/data/controllers`. Antes de retirar o restaurar emparejamientos, la integración comprueba que la app local esté configurada para la misma IP de consola que la entrada de HA; si no coincide, bloquea esas acciones y lo muestra en Diagnóstico. El reinicio del asistente archiva las identidades de esa app local y vincula sus archivos al respaldo de AVA1 y Uso a distancia. La restauración rechaza respaldos de otra dirección de consola, respalda el estado actual completo y devuelve su ID para deshacer la operación. Tanto el reinicio como la restauración intentan revertir HA y los perfiles locales si falla la actualización; registran cualquier fallo de la reversión. Todavía no incluyen captura ni verificación Bluetooth ni atribución individual de identidades a cada entrada. Las identidades antiguas en `/config/ps5-bt-lab/mandos` requieren una importación validada. La versión comprobada en HA exigía PS5Upload al crear la entrada; el código local ya admite crearla antes y emparejar AVA1 desde el panel, pero ese cambio aún no está desplegado ni verificado en HA.

El panel local consulta cada seis horas los metadatos de la última release estable de PS5Upload. Si hay una versión más nueva, muestra una sola tarjeta informativa con la versión de la consola y un enlace a las releases; cuando no hay tarjeta, el enlace queda alineado a la derecha bajo los controles de energía. La consulta no descarga ni instala un ELF.

Tras confirmar en el asistente que la consola ya está liberada, el código local comprueba si PS5Upload escucha. Si no está activo y el loader ELF existente responde, descarga solo el ELF de la release estable oficial, verifica nombre, origen, tamaño y SHA-256 cuando se publica, lo envía a la IP privada configurada y espera a que PS5Upload escuche antes de abrir el emparejamiento AVA1. Esta ruta aún no se ha desplegado ni probado en la consola. En la ruta sin jailbreak, la app local usa el cliente `rp` incluido para leer juegos y multimedia uno a uno. El asistente muestra el avance y conserva el último catálogo completo si falla un nuevo escaneo; el escaneo se verificó con pruebas locales, pero aún no con una consola real. El código del puente original permanece intacto.

## Estructura

- [`ps5_connect/`](ps5_connect/) contiene la app de HAOS, el servicio DDP y el cliente local de Uso a distancia. El código `rp` y su licencia GPL-3.0 están documentados en [`third_party/README.md`](ps5_connect/third_party/README.md).
- [`custom_components/ps5_connect/`](custom_components/ps5_connect/) contiene la integración, el panel y los servicios AVA1.
- [`ps5_connect/ui/`](ps5_connect/ui/) contiene la fuente sincronizable del mando visual.
- [`experimental/`](experimental/) y el código C++ conservan la base de `ps5-controller-bridge`. Sus [pruebas](tests/README.md), [guía del relay](docs/UPSTREAM_RELAY.md), [perfil](docs/PROFILES.md) y [resultados DS4](docs/DS4_FINDINGS.md) siguen documentados por separado.

La [procedencia del código incorporado](docs/SOURCE_PROVENANCE.md) registra revisiones y hashes de las fuentes. La integración nueva no migra entradas de las integraciones anteriores.

## Prueba de desarrollo en Home Assistant OS

1. Coloca `ps5_connect/` en la carpeta de apps locales de Home Assistant. En la instancia de desarrollo se presentó como `local_ps5_connect`; el Supervisor detectó `repository.yaml` y construyó la app localmente.
2. Instala e inicia la app desde **Ajustes → Apps**. Su opción `console_ip` admite la IPv4 privada de la consola; también puede quedar vacía para usar solo el descubrimiento.
3. Coloca `custom_components/ps5_connect/` en la carpeta `custom_components` de Home Assistant y reinicia Core. Agrega **PS5 Connect** en **Ajustes → Dispositivos y servicios** con la dirección de la consola. El asistente del panel puede iniciar el emparejamiento AVA1 cuando PS5Upload esté disponible; solicita allí el código visible de seis dígitos.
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

Faltan el encendido desde apagado, el control Bluetooth en vivo y una prueba de encendido después de apagar la consola. La pestaña Configuración avanza entre etapas, valida y guarda perfil, Uso a distancia, aplicación y enchufe sin escaneo manual de títulos. El PIN de Uso a distancia se consulta durante un intervalo breve si PS5Upload aún lo está generando; el usuario puede escribirlo si no llega. El catálogo se obtiene de PS5Upload y cruza `app.db` con las aplicaciones instaladas: en una consulta real, `app.db` tenía 19 IDs que no aparecían entre las 92 aplicaciones instaladas. Usar solo esa base mostraría opciones que ya no existen. Al guardar la aplicación se reutiliza el catálogo completo recién cargado durante el intervalo de actualización del coordinador, sin repetir inmediatamente la consulta. Aún falta conectar las elecciones con la secuencia de encendido completa. El [plan de diseño](docs/PS5_CONNECT_DESIGN.md) mantiene la lista de pasos de la experiencia final.

## Créditos y licencia

El historial y la licencia MIT de la base `ps5-controller-bridge` se conservan en este repositorio. Esa base incorpora trabajo de [eddeeh/dualsense-ps5-mitm](https://github.com/eddeeh/dualsense-ps5-mitm). Los módulos adaptados de PS5Upload y del proyecto de Home Assistant tienen procedencia propia; antes de publicar hay que resolver sus avisos y licencias según [SOURCE_PROVENANCE.md](docs/SOURCE_PROVENANCE.md).
