# Compatibilidad de identidades Bluetooth

Estado: revisión estática de PS5 Control 1.1.14 y ps5-controller-bridge 4af422b. No se leyó ni copió ninguna identidad privada.

| Dato | PS5 Control en HA | Puente clonado |
| --- | --- | --- |
| Metadatos | controller.json | profile.json |
| Informes HID | feature-XX.bin | feature-XX.bin |
| Registro de enlace | record.bin | bt-controller.bin |
| Tipo y dirección | campos type y address | campos type y address |

Ambos caminos validan el tipo de mando, la dirección y los informes antes de reservar el adaptador. Sus layouts de disco no son intercambiables directamente. El adaptador de PS5 Connect debe aceptar el formato existente, convertir solo el nombre de los metadatos y del registro en un directorio privado de ejecución, volver a validar con el puente y conservar el original sin modificaciones. Nunca se guardarán identidades ni claves en el checkout o los diagnósticos.

## Puertas antes de activar una identidad

1. Comparar las versiones concretas de los validadores de informe y registro para DualSense y DualShock 4.
2. Ensayar el adaptador con datos sintéticos y archivos inválidos; debe fallar antes de tomar el radio.
3. En HAOS, verificar los permisos de USB, DBus, red y adaptador Bluetooth necesarios para el mismo hardware que usa PS5 Control.
4. Comprobar que el nuevo servicio adquiere el mismo bloqueo exclusivo que las demás acciones. Una verificación y una sesión de botones no pueden coexistir.
5. Hacer una verificación neutral con una identidad real cuyo respaldo ya esté validado y confirmar la restauración del adaptador.
6. Solo después, probar varias pulsaciones con observación de la consola. La aceptación del comando por la API no basta.

El runtime actual de PS5 Control y el puente base aceptan secuencias finitas y cierran la conexión. El mando en vivo implementa ciclos interactivos con 3 segundos de inactividad y 20 segundos máximos desde la primera pulsación, alrededor de esas primitivas. Falta una prueba de hardware que confirme entrada repetida y restauración correcta. No se modificará el núcleo del puente para obtenerla.
