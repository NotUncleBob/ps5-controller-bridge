# PS5 Connect

PS5 Connect reúne en un repositorio de desarrollo la app de Home Assistant, una integración AVA1 para PS5Upload y la base de `ps5-controller-bridge`.

## Estado comprobado · 16 de diciembre de 2026

| Componente | Disponible ahora | Comprobación |
| --- | --- | --- |
| App de Home Assistant `local_ps5_connect` | Estado DDP, perfiles de Uso a distancia, escaneo gradual, encendido y pulsaciones Bluetooth con identidad guardada; dos referencias visuales para el icono de YouTube | Versión 0.3.29 activa en HAOS; el build y sus pruebas pasan. Falta probar el lanzamiento físico de YouTube con ambas firmas |
| Integración `ps5_connect` | Dispositivo PS5, `remote`, `switch`, sensor de energía, entidad por título y perfil, catálogo y panel | Versión 0.3.39 cargada tras reiniciar Core. El envío Bluetooth evita DDP; el sensor DDP sigue independiente |
| Automatizaciones y ayudas | Dos automatizaciones, cuatro scripts, dos escenas, `input_boolean` de modo de juego y `input_text` para ID del juego | Paquete `/config/packages/ps5_connect.yaml` cargado y validado |
| Panel PS5 Connect | Biblioteca y asistente con rutas de jailbreak y sin jailbreak, verificación Bluetooth, enchufes, mando visual y diagnóstico separado de DDP y AVA1 | El usuario comprobó el flujo; solo queda verificar el inicio de YouTube con la firma alternativa |
| Cliente Remote Play `rp` | Registro local de perfil con PIN y código de acceso; listado de nombres sin claves; retirada y reinicio con copia privada verificada, más restauración | Compiló en la imagen 0.2.0 y pasó sus pruebas C. Emparejamiento guardado en HAOS. La apertura de sesión sigue pendiente |
| Mando visual | Código local de cuatro botones y ciclos Bluetooth en vivo con cola serial | Implementado; falta probar las ventanas de 3 y 20 segundos con la consola real |

La app de host informa `on`, `rest` o `unknown` según DDP; `unknown` no demuestra un apagado físico. El asistente local ahora verifica una identidad Bluetooth guardada, exige confirmar que el mando físico está apagado y puede encender desde apagado con esa identidad. Luego comprueba el estado DDP y confirma la sesión de Uso a distancia; en la ruta liberada abre la aplicación elegida e inicia PS5Upload. El código reutiliza el watchdog y el límite de sesiones de `ps5ctl`. Reconoce perfiles `controller.json`/`record.bin` y perfiles anteriores del puente `profile.json`/`bt-controller.bin` que tengan un registro válido. Falta verificar el encendido físico desde apagado. Al detectar un solo DualShock 4, el asistente lee sus datos por USB y guarda el perfil sin reemplazar otros mandos. Si el mando ya tiene registro Bluetooth, el asistente propone verificarlo. Si solo está guardado por USB, muestra el éxito de la lectura y avanza a Enchufe sin cambiar el mando elegido. Para verificar el encendido se requiere un registro Bluetooth compatible. La preparación por USB del DualSense sigue pendiente. La importación explícita de identidades anteriores desde `/homeassistant/ps5-bt-lab/mandos` está implementada con montaje de solo lectura y copia validada; falta probarla en HAOS. Las operaciones de retirada y reinicio conservan respaldos privados verificados y pueden restaurarse.

En la comprobación final, la app estaba activa y el panel se servía, pero la PS5 `192.168.249.88` no respondió a ping ni a DDP y AVA1 expiró. Por eso Home Assistant tiene una entidad para el título y el perfil guardados en el alta, pero aún no puede enumerar el resto del catálogo y los usuarios; la integración los añadirá cuando vuelva a leer la consola. El sensor de energía usa `off` para “DDP sin respuesta” y expone `off_is_inferred: true`/`off_confirmed: false`; no confirma un apagado físico.

El panel local consulta cada seis horas los metadatos de la última release estable de PS5Upload. Si hay una versión más nueva, muestra una sola tarjeta informativa con la versión de la consola y un enlace a las releases; cuando no hay tarjeta, el enlace queda alineado a la derecha bajo los controles de energía. La consulta no descarga ni instala un ELF.

Tras confirmar en el asistente que la consola ya está liberada, el código local comprueba si PS5Upload escucha. Si no está activo y el loader ELF existente responde, descarga solo el ELF de la release estable oficial, verifica nombre, origen, tamaño y SHA-256 cuando se publica, y vuelve a comprobar que PS5Upload no haya arrancado durante la descarga antes de enviar el ELF a la IP privada configurada. Después espera a que PS5Upload escuche antes de abrir el emparejamiento AVA1. Falta verificar esta ruta en la consola. En la ruta sin jailbreak, la app local usa el cliente `rp` incluido para leer juegos y multimedia uno a uno. El asistente muestra el avance y conserva el último catálogo completo si falla un nuevo escaneo; si la app se reinicia durante la lectura, muestra que se interrumpió y ofrece reintentar. Al quitar el perfil activo, refresca la biblioteca sin conservar sus títulos como activos. El escaneo se verificó con pruebas locales, pero aún no con una consola real. El código del puente original permanece intacto.

En la ruta con jailbreak, el botón del perfil valida la cuenta, solicita el PIN mediante PS5Upload y registra Uso a distancia antes de avanzar a la aplicación. Si el PIN o el registro falla, se abre el formulario manual. El código de acceso opcional se introduce en el mando visual. La ruta sin jailbreak conserva sus campos de registro y su escaneo gradual.

El asistente avanza cuando la app confirma el registro o encuentra el perfil elegido entre los emparejamientos locales. **Probar sesión** permite comprobarlo por separado sin pulsar botones. El resultado se muestra en Diagnóstico. Un fallo conserva el emparejamiento y permite volver a probar. Si se edita el código de un perfil emparejado, el cliente lo guarda cuando la consola lo solicita y lo acepta.

El mando en vivo pide confirmar que el mando físico está apagado y prepara una sesión con la identidad verificada. El adaptador conserva su dirección original hasta la primera pulsación; después mantiene la dirección del mando durante tres segundos desde la última pulsación, con un máximo de veinte segundos desde la primera. Al vencer el plazo restaura la dirección original; una pulsación posterior inicia un ciclo nuevo. Cada pulsación se confirma individualmente. Esta ruta aún no se ha probado con hardware.

La prueba final del asistente pide apagar la consola y se habilita cuando DDP no la detecta encendida ni en reposo y existe un método de encendido configurado. La salida desde reposo se informa por separado y no marca como superada la prueba desde apagado.

Desde la integración 0.3.21, al guardar la elección del enchufe con una configuración válida, el asistente de administrador crea el tablero **PS5 Connect** en Lovelace. La vista de biblioteca utiliza las entidades de esa consola y conserva las condiciones de encendido del panel. El tablero sustituye al acceso del asistente en la barra lateral y la ruta original sigue disponible. Si otro tablero ocupa la dirección, el asistente conserva su contenido. Abrir el panel o reiniciar Home Assistant no crea tableros. La creación y el reintento se probaron con respuestas simuladas.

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
4. Verifica las entidades de reproducción y títulos, y abre el panel **PS5 Connect** de la barra lateral. La pantalla del servicio comprueba si el panel está disponible antes de abrirlo. Si falta y el usuario es administrador, ofrece ir a Dispositivos y servicios. Si la vista incrustada no tiene acceso a la navegación de Home Assistant, muestra instrucciones para entrar desde el menú lateral.

Para comprobar el árbol local sin instalar dependencias de ejecución en el equipo de desarrollo:

```sh
python -B -m unittest discover -s tests/ps5_connect -q
python -B -m unittest discover -s ps5_connect/host/tests -q
python -B ps5_connect/ui/sync_assets.py --check
node --check custom_components/ps5_connect/ps5-connect-panel.js
```

Las rutas de instalación, el empaquetado de imágenes y los requisitos para una publicación están en [HA_APP_PACKAGING.md](docs/HA_APP_PACKAGING.md). La [documentación oficial de Apps](https://contributors.home-assistant.io/apps/guides/repository/) explica cómo Home Assistant descubre un repositorio de apps; la [documentación de Marketplace](https://contributors.home-assistant.io/marketplace/guides/integrations/) cubre la distribución de integraciones.

## Pendiente antes de presentarlo como reemplazo

Antes de presentarlo como reemplazo faltan la prueba real de encendido desde apagado y tras un corte de luz, la preparación USB del DualSense, la prueba real de importación y la prueba física del mando en vivo. El escaneo gradual sin jailbreak conserva el catálogo anterior cuando falla una nueva lectura; sus tarjetas pueden abrir mediante Uso a distancia solo los títulos con lectura confirmada, cotejando nombre y posición con el catálogo guardado. Esta apertura aún no se ha probado con la consola real. La ruta con jailbreak usa el catálogo de PS5Upload y la aplicación elegida. El [plan de diseño](docs/PS5_CONNECT_DESIGN.md) mantiene los pasos de la experiencia final.

## Créditos y licencia

El historial y la licencia MIT de la base `ps5-controller-bridge` se conservan en este repositorio. Esa base incorpora trabajo de [eddeeh/dualsense-ps5-mitm](https://github.com/eddeeh/dualsense-ps5-mitm). Los módulos adaptados de PS5Upload y del proyecto de Home Assistant tienen procedencia propia; antes de publicar hay que resolver sus avisos y licencias según [SOURCE_PROVENANCE.md](docs/SOURCE_PROVENANCE.md).
