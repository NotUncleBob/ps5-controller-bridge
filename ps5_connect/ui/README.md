# Mando visual de PS5 Connect

Componente web reutilizable para el asistente y el panel. El archivo dualsense-pad.mjs registra ps5-connect-pad y carga dualsense-pad.css desde la misma carpeta.

Uso básico:

    <script type="module" src="./dualsense-pad.mjs"></script>
    <ps5-connect-pad mode="code"></ps5-connect-pad>

## Modos

- mode="code": muestra los diez botones admitidos para el código de cuatro dígitos. Actualiza la propiedad value y emite ps5-code-change con detail.value. No emite pulsaciones de consola.
- mode="live": muestra direcciones, botones de acción, hombros, Create, Options y PS. Emite ps5-button-press con detail.button. No realiza transporte ni reconexión.
- El botón Cerrar emite ps5-pad-close en ambos modos.

Los tres eventos hacen bubble y son composed, de modo que el formulario o panel pueden escucharlos desde fuera del Shadow DOM. El anfitrión debe tratar detail.button como un identificador de la lista admitida, no como una orden de red arbitraria. Identificadores: left, up, right, down, square, triangle, circle, cross, l1, l2, r1, r2, create, options, ps.

## Estado en vivo

El panel asigna los atributos state (disconnected, connecting, ready, sending, closing, error) y remaining-seconds. El componente solo los muestra. El controlador de la sesión implementa la cola de pulsaciones, el cierre tras 5 segundos de inactividad y el límite de 20 segundos desde la conexión. Puede usar disabled para bloquear los controles; Cerrar permanece disponible.

Para traducir la interfaz, asignar un objeto parcial a la propiedad labels; acepta codeTitle, liveTitle, codeHint, liveHint, close, codeInput, codeSlots, typeCode, undo, clear, dpad, face, empty, states y buttons. El valor del código solo se guarda en memoria del componente mientras está conectado y se borra al desmontarlo.

Los colores heredan las variables del tema de Home Assistant. El diseño no contiene imágenes ni marcas propietarias. Los botones usan elementos HTML nativos de 44 px o más y etiquetas accesibles.
