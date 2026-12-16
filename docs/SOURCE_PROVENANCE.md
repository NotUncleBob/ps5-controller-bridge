# Procedencia de código de PS5 Connect

Corte de fuente: 15 de diciembre de 2026. Este registro es para reproducir la importación local; no incluye identidades, claves, credenciales ni datos de la consola.

## Base

- ps5-controller-bridge: commit 4af422b. Este repositorio conserva su historial y el texto MIT original. Los archivos de su núcleo no se han editado.
- rp-ps5-homeassistant: rama wizard-ui, commit 4b38b6e. El servicio DDP de estado y despertar desde reposo en ps5_connect/host/ddp.py se adaptó de rp_ps5/backend/ps5ctl/console.py (SHA-256 de la fuente: 287b9c139e3d1e8aa39220744fc04ae072a7bed5852ad4e1020ee7e2ea81680e).
- Los módulos `ps5_connect/third_party/ps5ctl/bt` proceden de la misma revisión de rp-ps5-homeassistant. Se incorporaron los archivos de sesión, radio, emulación, modelos, registros y SDP, junto con su licencia GPL-3.0. El lector de registros y la emulación se adaptaron para reconocer los nombres de archivo del puente original sin modificar sus perfiles.
- La importación opcional de identidades anteriores en `ps5_connect/host/lab_import.py` adapta la validación de `rp_ps5/backend/ps5ctl/controllers.py` de esa revisión. Lee `mando.json`, reportes y `bt-controller.bin` del origen de solo lectura y publica una copia validada en los datos privados de la app.
- ha-ps5upload: HEAD 330ab3addea3c5cf52885b378c377a78a07f9c8e, con 35 rutas modificadas o sin seguimiento al momento del corte. El HEAD por sí solo no reproduce el árbol de trabajo importado; los archivos siguientes se tomaron del árbol local.
- `ps5_connect/host/assets/youtube.png` es la referencia visual del logo estándar obtenida de la imagen de YouTube (US) en PSPKG, cuya ficha identifica PPSA01650. El logo Y2JB se conserva desde la carátula local de PS5Upload.

## Fuentes AVA1 importadas o adaptadas

| Archivo en ha-ps5upload/custom_components/ps5upload | SHA-256 de la fuente |
| --- | --- |
| ava_client.py | b4d722114a848084b6c2e74c26073800b237cdd227d3ebaa08b351cbdd9b727d |
| ava_wire.py | dde437db828f8c430c052ee9078db7ee5dca6c677c9a8b469f8e33e49050428b |
| ava_crypto.py | 47763bf85522a443e75a671f1e5a2eac7137628e02f5baa82c4db5b9939be176 |
| covers.py | 642659ccdcfb1a082d47b080fd8583d52351a05b6c52a6ef527598ede4ce3b00 |
| profiles.py | 6c09e0bfb7ce9846e611847e2aabeb1900365abbb085dc6f663e8e84913807be |
| media_player.py | 6d8ca5af4aea24be7d63d2de17dec3bea4c90f5ad2c692c58c2742f107cc9dd7 |
| ps5upload-panel.js | e53554016a4ef7372e30b50909f849d48b7f2fbe2c580e6e03e829f2d976ae25 |

Los módulos de la integración nueva tienen adaptaciones de dominio y API; sus hashes actuales se fijan en los commits de este repositorio.

## Puerta para una publicación

ha-ps5upload y rp-ps5-homeassistant no tenían un LICENSE raíz en este corte. Antes de publicar, confirmar las licencias y avisos de sus archivos propios y de las dependencias incorporadas, y fijar una revisión reproducible de los cambios locales de ha-ps5upload. La app local en HA puede probarse antes de esa publicación.
