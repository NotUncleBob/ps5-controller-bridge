# PS5 Connect — diseño de la integración

Estado: diseño vigente al 15 de diciembre de 2026. El repositorio independiente es local y todavía no está publicado. La fusión está en desarrollo; las partes comprobadas se enumeran a continuación.

## Estado de implementación (registro previo)

Las observaciones siguientes describen la primera instalación de desarrollo. El código 0.3.4 de este repositorio ya incluye envío condicional de PS5Upload, encendido Bluetooth con identidad guardada y una sesión de mando en vivo de cinco segundos ociosa y veinte segundos máximos. Se probó con simulaciones; todavía faltan despliegue y prueba física en HAOS. El desarrollo y los cambios se mantienen únicamente en `ps5-controller-bridge`, conforme al alcance indicado por el usuario.

- La app local de Home Assistant y la integración AVA1 de PS5 Connect están instaladas como desarrollo. La app detecta el estado DDP de la consola; la integración y el panel 0.1.2 están cargados.
- La lectura real devolvió cuatro perfiles, 92 títulos con inventario completo y 92 carátulas. El panel muestra biblioteca y perfiles.
- La pestaña Configuración local muestra una etapa por vez: equipamiento, perfil, Uso a distancia, aplicación y enchufe. Carga automáticamente las entidades `switch`; lee los perfiles sin esperar al catálogo y solicita los títulos al llegar a la aplicación. Valida y avanza después de guardar cada elección. El código local también registra y retira perfiles de Uso a distancia, y puede reiniciar y restaurar el estado AVA1 y Remote Play con copias verificadas. Lista las identidades privadas de mandos, permite archivarlas tras confirmar y las incorpora al reinicio y restauración del asistente. La etapa de estado ofrece «Encender» cuando hay un método disponible y comprueba por DDP la respuesta de la consola tras despertar desde reposo o solicitar el inicio a PS5 Control. Una solicitud sin respuesta se muestra como no verificada. Esa versión todavía no está instalada en HAOS. Faltan el mando Bluetooth y la prueba final desde apagado; la etapa de estado no anuncia éxito hasta tenerlas.
- Las instalaciones anteriores de PS5 Control y PS5Upload se respaldaron con sus rutas originales y se retiraron de Home Assistant. La automatización de actualización de PS5Upload quedó desactivada porque invocaba un servicio ya retirado; su definición se conservó.
- Siguen pendientes la preparación automática de la consola, el encendido desde apagado, el control Bluetooth en vivo y la validación del flujo completo. El código local ya puede enviar un despertar DDP desde reposo con un perfil de Uso a distancia y comprobar que la consola responde `on`; no se ha probado aún en hardware.

## 1. Fuentes y alcance

| Fuente | Estado observado | Qué aporta |
| --- | --- | --- |
| ps5-controller-bridge | base de este repositorio, commit 4af422b | motor Bluetooth, perfiles, validación, secuencias y recuperación del adaptador |
| rp-ps5-homeassistant | rama wizard-ui, commit 4b38b6e, versión 1.1.14 | asistente, control de energía, Remote Play, USB, diagnósticos y experiencia ya probada en HA |
| ha-ps5upload | commit 330ab3a y cambios locales aún sin commit | cliente AVA1, perfiles, biblioteca, portadas, actualizaciones y panel visual |

Se han conservado intactos los archivos del núcleo de ps5-controller-bridge. La fusión añadirá adaptadores, orquestación, empaquetado y UI alrededor de él. Los módulos AVA1 de ha-ps5upload se importaron del árbol local y quedaron registrados en una lista de procedencia: clonar únicamente su HEAD habría omitido cambios recientes. No se incorporaron perfiles privados, claves, capturas, archivos ignorados ni datos de la consola.

El trabajo de «Ajustar la UI» de PS5 Control terminó en la versión 1.1.14 y sirve de referencia para esta interfaz. Esa instalación anterior se retiró de Home Assistant después de validar su respaldo; el código de acceso se representó entonces mediante un modal.

## 2. Producto y distribución

PS5 Connect será un solo producto para el usuario, compuesto por:

1. Una app de Home Assistant, encargada de Bluetooth, USB, Remote Play, energía, trabajos y diagnóstico del host.
2. Una integración de Home Assistant, encargada de datos y servicios AVA1, entidades, biblioteca, portadas y panel.
3. Una interfaz unificada, con asistente de instalación y panel cotidiano.

El repositorio de desarrollo y de la app de HA es `ps5-controller-bridge`. La app tiene su carpeta `ps5_connect` y el manifiesto `repository.yaml`. Si se distribuye la integración mediante Marketplace/HACS, el paquete se generará desde esta fuente. Se mantiene una sola fuente de código.

Instalar el paquete de HA es el requisito técnico para mostrar el asistente. Dentro del asistente, el orden visible será: preparar la consola, comprobar el loader, disponer de PS5Upload y solo entonces activar el perfil y las entidades de PS5 Connect. No se presentará la instalación del paquete como si hubiera ocurrido después de su propio asistente.

Antes de publicar se cerrará una matriz de procedencia y licencias de cada componente importado, conservando avisos y versiones. La nueva identidad visible será «PS5 Connect» en app, integración, panel, navegación, diagnósticos y documentación.

## 3. Arquitectura y responsabilidades

| Capa | Responsabilidad | Fuente prioritaria |
| --- | --- | --- |
| Panel y asistente | una navegación, estados, formularios y mando visual | aspecto del panel PS5Upload; flujo del asistente PS5 Control |
| Coordinador de HA | estado de la consola, operaciones, servicios, entidades y títulos por ID estable | ha-ps5upload |
| Servicio de la app | trabajos de configuración, energía, Remote Play, USB, Bluetooth y recuperación | PS5 Control |
| Adaptador del puente | traducir órdenes de la app a la interfaz pública del puente, gestionar una sesión interactiva | archivos nuevos alrededor de ps5-controller-bridge |
| API de la consola | perfiles, activación, biblioteca, ejecución y actualizaciones cuando PS5Upload está disponible | cliente AVA1 existente |

La integración ps5_connect será dueña de la preparación de la consola: reutilizará una sola copia de los módulos bootstrap.py y elf_delivery.py de ha-ps5upload, más sus servicios de versiones. El asistente y la app invocarán esa operación mediante el coordinador; no tendrán otra implementación del envío.

El panel consulta al coordinador y dispara trabajos con identificadores y estados visibles. El servicio de la app conserva la propiedad exclusiva del adaptador Bluetooth. Un único coordinador de operaciones impide que verificación, mando virtual, encendido y recuperación usen el radio a la vez. Los trabajos siguen siendo observables y cancelables; un error incluye su etapa y una acción concreta para continuar.

Antes de integrar el mando, se probará la compatibilidad entre los perfiles que usa PS5 Control desplegado y el runtime del puente clonado: formato de identidad, reportes, secuencias, propiedad del bloqueo Bluetooth y restauración. También se comprobarán en HAOS los permisos del adaptador, USB, DBus y red que ya requiere la app. Cualquier ajuste de formato irá en un adaptador nuevo; el núcleo del puente seguirá intacto. No se importará una identidad real hasta superar estas comprobaciones.

El panel debe mostrar por separado «consola disponible», «PS5Upload disponible», «identidad Bluetooth lista» y «Remote Play listo». Así una caída temporal de AVA1 no se confunde con una instalación perdida. La app y la integración comparten identificadores estables de consola y perfil, no copias divergentes del mismo estado.

## 4. Preparación y flujo de instalación

El asistente conserva la lógica adaptativa actual, con una sola acción principal por pantalla. Esa acción guarda/valida y avanza. Los nombres de las etapas se renumeran de forma consecutiva al ocultar las que ya no son necesarias.

| Etapa visible | Comportamiento propuesto |
| --- | --- |
| Bienvenida y equipamiento | seleccionar jailbreak, tipo de mando y enchufe; guardar con «Guardar equipamiento». El icono del idioma queda sobre su selector en móvil. |
| Consola y preparación | tras guardar, si se eligió cargar jailbreak, mostrar el modal «La consola debe estar encendida y liberada» y el botón «Ya tengo la consola encendida y el jailbreak listo». Después comprobar el loader y PS5Upload. Reutilizar los métodos de carga ya probados; registrar el resultado de cada comprobación. |
| Uso a distancia | listar nombres de perfiles de la consola desde PS5Upload; seleccionar uno. Validar identidad, activación y datos de cuenta; si el perfil está inactivo, activarlo mediante la API existente y verificar de nuevo antes de habilitar «Continuar». Mantenerlo deshabilitado mientras se verifica. Conservar el ingreso visible de PIN o código que todavía sea necesario para el emparejamiento. |
| Aplicación de liberación | elegir entre títulos instalados del catálogo de PS5Upload por AVA1, sin escaneo manual de la UI. Contrastar `app.db` con la instalación, bloquear la elección si la lista es parcial y mostrar nombre e ID. |
| Mando y clave | reutilizar USB/Bluetooth y lectura ya probados. Ofrecer cambio de identidad o reemparejamiento si el perfil previo ya no existe. |
| Verificación y activación | antes de verificar Bluetooth, pedir confirmación de que el DualSense o DualShock 4 real elegido está apagado. Al terminar un trabajo correcto, avanzar automáticamente. |
| Enchufe | consultar entidades switch al entrar y cargar el selector de inmediato; permitir refrescar. Guardar la elección con la acción principal. |
| Éxito | sugerir apagar la consola para probar el encendido desde cero; mostrar «Encender», el progreso completo y el resultado. |

La lista de perfiles no debe seleccionar a ciegas un registro ambiguo. Si la API devuelve usuarios duplicados o un slot indeterminado, el asistente pide resolverlo y no activa otro perfil por suposición. «Ya emparejado» incluirá una acción clara para quitar o reemparejar, con confirmación antes de eliminar datos. Los campos de ID base64, PIN y código de cuatro botones permanecen visibles mientras se escriben, según la preferencia del usuario.

### Biblioteca y arranque desde apagado

Una consulta de solo lectura a la HA activa el 15 de diciembre de 2026 devolvió source=ava1, 92 títulos con 92 IDs únicos, ningún nombre vacío, incomplete=false y registered_unavailable=false. Esto verifica que la biblioteca reemplaza el escaneo manual en el estado actual de la consola.

Una consulta posterior a la API local de PS5Upload devolvió 111 IDs válidos en `app.db` y 92 aplicaciones instaladas: 19 IDs de la base no estaban instalados. Por eso la lista de selección no debe depender solo de `app.db`; el cruce actual evita esas opciones obsoletas. La consulta fue de solo lectura y no modificó la consola.

La biblioteca AVA1 ofrece ID de título, nombre y estado de completitud. El selector guardará el ID estable; excluirá títulos de sistema o no ejecutables. Si la respuesta indica inventario incompleto, conservará la selección anterior y mostrará que falta verificar títulos: no interpretará una ausencia temporal como desinstalación.

Hay una dependencia importante: al encender desde apagado, PS5Upload puede no responder todavía. La aplicación elegida para liberar la consola debe poder abrirse mediante el camino de Remote Play existente antes de disponer de AVA1. Se verificará en hardware que el nombre/ID obtenido por AVA1 permite esa apertura sin el escaneo OCR completo. Si requiere una ubicación de navegación, se calculará solo para la aplicación elegida y se guardará junto al ID; no se reinstalará el escaneo manual de toda la biblioteca. La ejecución normal de títulos, cuando AVA1 esté disponible, usará su ID.

## 5. Panel cotidiano y configuración

El panel final toma como base visual el de ha-ps5upload: estado, actualización, aplicación en ejecución, biblioteca con portadas, búsqueda y controles de consola. Añade «Encender», el mando virtual y la cronología de las acciones de energía. Las acciones duplicadas que hacen lo mismo se unifican en una sola tarjeta; los botones secundarios se alinean de forma consistente. El panel y el asistente usan los mismos tokens de color, espaciado, estados de carga y componentes móviles.

La vista Configuración final contendrá equipo, perfil activo, identidad del mando, enchufe, diagnóstico de conexiones y versiones. Permitirá eliminar un emparejamiento de mando y reiniciar la configuración completa con un modal que muestre exactamente los datos afectados. Antes de cualquier migración o reinicio con pérdida de datos, se creará y validará un respaldo. Los datos de las instalaciones anteriores de rp_ps5 y ps5upload ya se respaldaron con sus rutas originales y se retiraron de Home Assistant por instrucción del usuario; el respaldo se conserva para restauración. La pestaña actual solo valida y guarda las elecciones de perfil, título y enchufe.

Una futura migración de entidades identificará la consola y los títulos por IDs estables. Mantendrá un mapa entre los IDs antiguos de rp_ps5, basados en categoría/índice/nombre, y los nuevos IDs AVA1. La instalación de desarrollo actual se hizo desde cero después de respaldar y retirar las entradas anteriores; todavía no se ha implementado una importación automática. En una migración futura se informará de posibles duplicados y se resolverán después de comprobar las entradas nuevas.

## 6. Diseño del DualSense y mando interactivo

La versión 1.1.14 ya usa un modal con cruceta, botones de hombro, triángulo y cuadrado para introducir el código de acceso. En PS5 Connect tendrá dos modos visualmente distintos:

| Modo | Título y estado | Efecto al tocar |
| --- | --- | --- |
| Código del perfil | «Introducir código del perfil», cuatro casillas visibles y aclaración «Se escribe aquí» | agrega un símbolo/dígito al formulario; no envía una pulsación a la consola |
| Mando en vivo | «Mando conectado a la PS5», estado de sesión y contador | envía una pulsación real; confirma recepción o muestra el error |

Ambos usarán una silueta liviana inspirada en el DualSense, sin imagen o marca propietaria copiada: hombros en dos grupos laterales, cruceta a la izquierda, botones de acción a la derecha y controles centrales. En el código de perfil se muestran solo los diez botones admitidos, cada uno con símbolo y número; las cuatro elecciones, Deshacer y Borrar son accesibles sin desplazamiento horizontal. En el mando en vivo se muestran direcciones, cruz, círculo, cuadrado, triángulo, PS, Options y hombros conforme a las capacidades verificadas del puente. No se dibujan sticks analógicos funcionales si el puente solo envía botones discretos.

En móvil, las superficies táctiles miden al menos 44 × 44 px, caben en el ancho disponible, muestran estado presionado y mantienen contraste en temas claro/oscuro. Los nombres accesibles describen la acción y el modo; hay soporte para teclado, lector de pantalla y reducción de movimiento. El fondo del mando no se usa como superficie de toque para evitar comandos accidentales. El botón de cerrar/cancelar siempre es visible.

La sesión interactiva tiene una cola serial. Cada pulsación se acepta una vez, se emite y se libera antes de la siguiente. Tras 5 segundos sin nuevas pulsaciones se cierra; aunque haya actividad, se cierra a los 20 segundos desde que la conexión queda establecida. Si el usuario pulsa después, se establece una sesión nueva. El panel muestra «Conectando», «Listo», «Enviando», «Cerrando» y errores recuperables. No reenvía automáticamente comandos tras un fallo. El adaptador nuevo debe reutilizar los constructores de reportes, bloqueo del radio y restauración del puente sin modificar su núcleo. La viabilidad de mantener una conexión abierta para varios botones se valida con una prueba aislada frente al límite actual de 20 segundos de las secuencias del puente antes de prometer el comportamiento en la UI.

## 7. Contratos y estados que se deben fijar

- Perfil: ID de consola, slot confirmado, nombre, account_id_b64, estado de activación y datos de emparejamiento. PIN y código del perfil son campos de UI temporales; los secretos no aparecen en logs ni diagnósticos.
- Título: title_id como clave primaria; nombre, origen, sistema, portada y estado de disponibilidad como atributos. La configuración de arranque agrega el dato mínimo que Remote Play necesite antes de que AVA1 esté disponible.
- Identidad Bluetooth: nombre, tipo, estado de clave, última verificación y estado del mando real. Ningún estado «listo» se infiere solo por existir un archivo.
- Trabajo: ID, etapa, progreso, resultado y error accionable. Las acciones del asistente avanzan solo después de validar el resultado persistido.
- Estado de instalación: paquete instalado, consola preparada, PS5Upload disponible, Remote Play registrado, Bluetooth verificado y prueba final. Cada estado es independiente y reanudable.

Los cambios de esquema serán versionados. La migración se ensaya con una copia de datos antes de aplicarla a la instalación real y registra qué entradas importó, conservó o no pudo asociar.

## 8. Implementación y criterios de aceptación

1. Congelar la procedencia de las dos fuentes HA, especialmente los cambios locales de ha-ps5upload; inventariar licencias y datos privados que deben excluirse.
2. Crear el empaquetado de la app y el dominio ps5_connect, con un coordinador y una API de trabajos compartidos. Mantener el puente intacto.
3. Integrar el cliente AVA1 y el panel, verificar catálogo/perfiles en consola y resolver el arranque sin API desde apagado.
4. Rehacer el asistente sobre los estados anteriores: preparación, perfiles, título de liberación, mando, enchufe y éxito.
5. Añadir la sesión interactiva y las dos variantes del mando visual; probar serialización, tiempo ocioso, límite total y recuperación del radio.
6. Migrar configuraciones y entidades sin pérdida, comprobar traducciones y empaquetar los dos canales de distribución.
7. Probar en el orden real: instalación limpia, perfil nuevo, perfil obsoleto, consola apagada, recuperación tras corte, biblioteca incompleta, mando real apagado/encendido, enchufe ausente, reinicio de HA y reset con respaldo.

Se considera terminada la fusión cuando un usuario nuevo puede completar el asistente sin escanear manualmente todos los títulos, ver la biblioteca y actualizaciones, apagar y encender la consola desde el panel, enviar varias pulsaciones en una sesión Bluetooth y recuperar la configuración tras reiniciar HA. La prueba de hardware debe comprobar la reacción observada en la consola, no solo que la API aceptó el comando.

## Referencias de empaquetado

- Home Assistant Apps: https://contributors.home-assistant.io/apps/guides/repository/
- Home Assistant Marketplace, estructura: https://contributors.home-assistant.io/marketplace/reference/repository-structure/
- Home Assistant Marketplace, integraciones: https://contributors.home-assistant.io/marketplace/guides/integrations/
