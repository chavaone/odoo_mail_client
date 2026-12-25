# STEG Mail / Odoo Mail Client

Aplicación de correo para Odoo 18 Community. **v0.3 de pruebas (18.0.0.3.0)**.
Consulte [ROADMAP.md](ROADMAP.md) para el plan, incluida la integración con chatter.
Licencia AGPL-3.0.

## Qué hace el núcleo (v0.1–v0.3)

- Cliente OWL de tres paneles integrado en el backend de Odoo, con navegación adaptativa a pantallas estrechas.
- Bandeja de entrada unificada, lista de cuentas y carpetas/subcarpetas, enviados, no leídos y destacados, indexación y paginación.
- Agrupación por conversaciones según Message-ID, References e In-Reply-To dentro de cada buzón, nunca por coincidencia de asunto. Al actualizar, las cabeceras existentes se agrupan sin acceder al servidor.
- Búsqueda local por cabeceras y texto previamente descargado; búsqueda IMAP TEXT por carpeta, incluso para mensajes anteriores al histórico inicial. Máximo 100 resultados remotos por operación (los más recientes por UID), que se indexan localmente.
- Lectura de texto y HTML inerte. El HTML se reconstruye con una lista blanca de etiquetas y sin atributos; imágenes remotas, estilos, formularios, scripts y enlaces activos se omiten.
- Indexación de metadatos de adjuntos y descarga bajo demanda, siempre autenticada y limitada por la pertenencia al buzón. No se crean adjuntos públicos ni se almacena el fichero binario.
- Reconciliación de mensajes por huella SHA-256 del mensaje RFC completo al consultarlo. Las ubicaciones IMAP se conservan; las referencias antiguas siguen resolviendo al mensaje canónico. No fusiona por Message-ID ni entre cuentas.
- Cuentas IMAP con TLS verificado (TLS implícito o STARTTLS), autorización explícita por cuenta, registro de sincronización, caché configurable.
- Sigue siendo **estrictamente de solo lectura respecto a IMAP**: EXAMINE, UID SEARCH, UID FETCH BODY.PEEK. Sin SMTP ni acciones de escritura.

## Novedades de v0.3

Dos módulos opcionales sobre el núcleo `steg_mail`:

### STEG Mail - Contacts and Affiliation (`steg_mail_partner`)

- Identifica contactos por la dirección completa de remitente, destinatarios y CC. No elimina puntos ni etiquetas +, ni confunde direcciones diferentes. Excluye la propia dirección del buzón de las asociaciones automáticas. Si una dirección corresponde a varios contactos, incluso archivados, los presenta como posibles coincidencias y no crea una asociación automática.
- Panel de contactos en el lector: acceso a la ficha, historial de correos y vinculación explícita a otros contactos con permiso de edición del buzón.
- Botón Emails en la ficha de contacto: historial de los mensajes indexados, incluidos los que ya no están disponibles en IMAP, siempre filtrado por los buzones activos autorizados. No depende del usuario que creó el vínculo.
- Perfiles de afiliación configurables: desde Mail > Configuration > Affiliation profiles, seleccionar el modelo `res.partner` si la información de afiliación está en el contacto, o el modelo de afiliación si tiene una relación Many2one almacenada a `res.partner`. Elegir hasta 15 campos escalares almacenados o Many2one de interés. Los perfiles se muestran únicamente si el usuario tiene permiso de lectura del registro y de cada campo seleccionado. Evitar seleccionar campos sensibles que no sean necesarios. No requiere instalar ni depende de una versión concreta de `steg_afiliacion`; hay que configurar los campos reales en vuestra base.
- La instalación indexa las direcciones de las cabeceras existentes sin conectarse a IMAP. Una coincidencia de dirección no acredita la identidad del remitente.

### STEG Mail - Chatter (`steg_mail_chatter`)

- Botón Emails en el chatter de los documentos permitidos: consultar y abrir en el cliente los correos vinculados, buscar un correo indexado y vincularlo, o retirar una referencia sin borrar el correo.
- Desde un correo, buscar y enlazar un documento Odoo; abrirlo desde el panel de documentos vinculados. Permite vincular un mensaje concreto o toda su conversación (incluye las respuestas futuras que la sincronización indexe en esa conversación).
- Mail > Configuration > Chatter documents permite autorizar modelos persistentes con chatter. Se habilita Contactos y se proponen facturas, gastos y eventos si están instalados y tienen chatter. Revisar la lista; se puede archivar un modelo o deshabilitar vínculos de conversación.
- Si también se instala Contacts and Affiliation, el historial automático de contactos en el chatter se puede activar en la política de Contactos **y** en cada cuenta. Desactivado de inicio. No modifica el correo remoto.
- Los permisos se verifican en servidor: lectura del documento y pertenencia activa al buzón para consultar; rol editor/manager y permiso de escritura del documento para enlazar o retirar referencias. Los administradores no adquieren acceso automático al correo. No se crean `mail.message` ni adjuntos del chatter, ni se suscribe o notifica a seguidores. Los enlaces son referencias privadas al índice del correo. No se publican correos en la cronología nativa.

## Actualización desde v0.2

1. Hacer copia de seguridad y actualizar el repositorio en `addons_path`. Reiniciar Odoo.
2. Actualizar primero el módulo **STEG Mail** (`steg_mail`) desde Apps.
3. Actualizar lista de aplicaciones, retirar el filtro Apps si es necesario e instalar **STEG Mail - Contacts and Affiliation** y **STEG Mail - Chatter**. Son independientes: instalar ambos para obtener todas las funciones. Recargar el navegador.
4. Revisar los roles Reader/Editor/Manager de cada cuenta. Reader consulta; Editor y Manager pueden modificar asociaciones locales, no modificar los mensajes de IMAP.
5. Configurar los perfiles de afiliación y documentos de chatter. Probar con dos usuarios con acceso a buzones distintos y una cuenta de prueba. Activar el historial automático del chatter solo en los buzones donde sea adecuado.

Alternativa mediante CLI, adaptando rutas al despliegue (sin habilitar secretos en la base de pruebas):
```bash
odoo -d odoo_test_mail --addons-path=/path/odoo/addons,/path/this/repository -u steg_mail --stop-after-init
odoo -d odoo_test_mail --addons-path=/path/odoo/addons,/path/this/repository -i steg_mail_partner,steg_mail_chatter --stop-after-init
```

## Actualización desde v0.1

1. Actualizar el código del repositorio en la ruta incluida en `addons_path` y reiniciar el proceso Odoo.
2. Actualizar **STEG Mail** desde Apps. Alternativamente, ejecutar Odoo con `-d <base_de_pruebas> -u steg_mail --stop-after-init` según vuestro despliegue. Hacer copia previa.
3. La migración 18.0.0.2.0 crea las conversaciones a partir de las cabeceras ya indexadas. No se conecta a IMAP durante esta migración.
4. Recargar el navegador para obtener los nuevos assets del backend.
5. Entrar en Mail > Mailbox (el cliente nuevo). Se conserva Mail > Indexed messages para consultar las vistas nativas.
6. Seleccionar una carpeta y usar el icono de nube para buscar en el servidor; el buscador normal trabaja sobre el índice local. El icono de refresco del cliente actualiza la vista local; la sincronización de cuentas se gestiona desde Configuración o su cron.

## Instalación inicial en una base desechable de pruebas

1. Clonar este repositorio en una ruta que forme parte de `addons_path`. El directorio del addon debe llamarse `steg_mail`.
2. En un buzón de pruebas que no contenga comunicaciones reales, facilitar al contenedor Odoo variables de entorno (por Portainer, compose o equivalente):
   - `STEG_MAIL_ALLOWED_DB`: nombre **exacto** de la base autorizada.
   - `STEG_MAIL_SECRET_TEST`: contraseña del buzón de pruebas.
   No introducir contraseñas en Odoo ni Git. No reutilizar estas variables en un entorno reconstruido desde producción. Mantener el secreto restringido al proceso/contenedor.
3. Reiniciar el servicio para aplicar el entorno. Actualizar lista de Apps e instalar **STEG Mail**.
4. En Ajustes > Usuarios, asignar el grupo **Mailbox administrator** a la persona de configuración y **Mailbox user** a quienes consultarán correos. Incluso el administrador funcional necesita pertenencia explícita al buzón para consultar sus mensajes.
5. En Mail > Configuration > Mail accounts, crear una cuenta. Introducir los parámetros IMAP del proveedor, el login y el **nombre** de variable `STEG_MAIL_SECRET_TEST` (no su valor).
6. Añadir los usuarios autorizados. Pulsar Test IMAP y Discover folders. Revisar las carpetas seleccionadas, fecha inicial (90 días por defecto), frecuencia y límites.
7. Activar Sync enabled y pulsar Synchronize now. Repetir si quedan lotes pendientes. Entrar en Mail > Mailbox y abrir un mensaje.
8. Una vez comprobado, opcionalmente activar la acción planificada `STEG Mail: synchronize read-only mailboxes` (desactivada al instalar). Cada ejecución toma una cuenta; la frecuencia individual y el límite de carpetas pueden prolongar el intervalo real.

### Seguridad en Odoo Test

La variable `STEG_MAIL_ALLOWED_DB` es un permiso externo a la base: sin coincidencia exacta no habrá conexión IMAP (incluyendo pruebas, vistas previas, búsqueda remota y descargas). En un clon de producción no habilitarla ni copiar secretos. **Esto no borra el contenido ya indexado de un clon**: si se clona una base con correos y caché, revisar/sanitizar el clon y sus permisos antes de dar acceso a otras personas.
Las cuentas archivadas no sincronizan. Las cabeceras históricas se conservan aunque el mensaje desaparezca; no hay borrado automático de esas cabeceras. Las vistas previas caducan según el parámetro de la cuenta; los logs caducan a los 90 días. Los superusuarios técnicos siguen siendo privilegiados.
La autorización del cliente se restringe a la pertenencia explícita, incluso para el administrador de cuentas.

## Límites deliberados de v0.3

- No incorpora todavía SMTP, respuestas, reenvíos, borradores, notas ni modificaciones IMAP. Estos son los siguientes hitos. El chatter permite consultar referencias, pero no enviar correos desde él.
- El inventario UID de cada carpeta se consulta completo y las cabeceras/flags se actualizan por lotes. No es tiempo real. La bandeja unificada solo incluye carpetas identificadas como INBOX; Enviados solo las anunciadas por el servidor con el atributo especial Sent. Las demás siguen navegables individualmente.
- Leer en Odoo no cambia la bandera IMAP ni marca el mensaje como leído. Los estados de lectura reflejan la última sincronización realizada.
- La búsqueda remota se limita a una carpeta concreta y a 100 resultados. Algunos proveedores no admiten CHARSET UTF-8 en SEARCH.
- La vista previa y la descarga de adjuntos requieren descargar temporalmente el mensaje íntegro y comprobar su tamaño. Se aplica el límite configurable de la cuenta (5 MB por defecto, máximo 20 MB). Mensajes más grandes no se descargan; la consulta parcial de adjuntos por MIME se deja para una optimización posterior. No hay previsualización activa de PDF/HTML ni apertura de enlaces de correo.
- Los metadatos de adjuntos se indexan al abrir el mensaje, no durante la sincronización inicial.
- La deduplicación entre ubicaciones es diferida hasta verificar el contenido completo. Si se mueve una comunicación no consultada, puede aparecer como otra entrada hasta verificar ambas copias. Las diferencias de bytes impiden fusionarlas por seguridad.
- El refresco de la interfaz consulta el índice local, no ejecuta la sincronización de todas las cuentas.
- No se ha instalado en un Odoo real ni conectado a un proveedor real desde el entorno de desarrollo.

## Validación

Pruebas del transporte, MIME e identificación de direcciones (solo biblioteca estándar Python):
```bash
python3 -m unittest discover -s tests -v
```

Pruebas ORM/ACL preparadas para Odoo (requieren instalación real y base de datos de pruebas):
```bash
odoo -d odoo_test_mail --addons-path=/path/odoo/addons,/path/this/repository -i steg_mail,steg_mail_partner,steg_mail_chatter --test-enable --test-tags /steg_mail,/steg_mail_partner,/steg_mail_chatter --stop-after-init
```
Adaptar el comando y las rutas a la instalación. Ejecutar sin los secretos habilitados. Comprobar especialmente el arranque de assets OWL, actualización desde v0.1, acceso por buzón, adjuntos, agrupación, búsqueda remota y sincronización con un buzón dedicado antes de producción.

En v0.3 se añaden casos ORM de historial por contacto, direcciones duplicadas, referencias de chatter, respuestas indexadas futuras y revocación del acceso. Estas pruebas requieren Odoo 18; no se han ejecutado en el entorno de desarrollo. Comprobar manualmente los assets, perfiles reales de afiliación y el diálogo del chatter antes de producción.
