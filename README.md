# STEG Mail / Odoo Mail Client

Aplicación de correo para Odoo 18 Community. **v0.7.2 de pruebas (18.0.0.7.2)**.
Consulte [ROADMAP.md](ROADMAP.md) para el plan, incluida la integración con chatter.
Licencia AGPL-3.0.

## Qué hace el núcleo (v0.1–v0.7)

- Cliente OWL de tres paneles integrado en el backend de Odoo, con navegación adaptativa a pantallas estrechas.
- Bandeja de entrada unificada, lista de cuentas y carpetas/subcarpetas, enviados, no leídos y destacados, indexación y paginación.
- Agrupación por conversaciones según Message-ID, References e In-Reply-To dentro de cada buzón, nunca por coincidencia de asunto. Al actualizar, las cabeceras existentes se agrupan sin acceder al servidor.
- Búsqueda local por cabeceras y texto previamente descargado; búsqueda IMAP TEXT por carpeta, incluso para mensajes anteriores al histórico inicial. Máximo 100 resultados remotos por operación (los más recientes por UID), que se indexan localmente.
- Lectura de texto y HTML inerte. El HTML se reconstruye con una lista blanca de etiquetas y sin atributos; imágenes remotas, estilos, formularios, scripts y enlaces activos se omiten.
- Indexación de metadatos de adjuntos y descarga bajo demanda, siempre autenticada y limitada por la pertenencia al buzón. No se crean adjuntos públicos ni se almacena el fichero binario.
- Reconciliación de mensajes por huella SHA-256 del mensaje RFC completo al consultarlo. Las ubicaciones IMAP se conservan; las referencias antiguas siguen resolviendo al mensaje canónico. No fusiona por Message-ID ni entre cuentas.
- Cuentas IMAP con TLS verificado (TLS implícito o STARTTLS), autorización explícita por cuenta, registro de sincronización, caché configurable.
- El núcleo sin el addon de envío sigue siendo **de solo lectura respecto a IMAP**. El addon opcional v0.4 activa SMTP y operaciones IMAP explícitas por cuenta.

## v0.7.2 — credenciales cifradas con clave maestra

Las contraseñas IMAP y SMTP se introducen directamente en la ficha del buzón.
Se guardan cifradas mediante Fernet (biblioteca Python `cryptography`, dependiente
del entorno de Odoo) en un modelo privado sin ACL de usuario. Los campos del
formulario no se almacenan, no se exportan y se leen siempre vacíos; una casilla
indica si hay una contraseña cifrada. Nunca se muestra la contraseña anterior.

### Activación y actualización

1. Hacer copia de seguridad de la base y del despliegue. Actualizar el código.
2. Generar en un entorno seguro una clave Fernet aleatoria de 32 bytes codificada
   en base64 URL-safe (44 caracteres):

   ```bash
   python3 -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
   ```

3. En el servicio Odoo de Portainer/Compose, configurar
   `STEG_MAIL_MASTER_KEY` con esa clave y mantener `STEG_MAIL_ALLOWED_DB`
   con el nombre exacto de la base autorizada. Usar claves distintas por
   entorno y guardar una copia segura separada de las copias de PostgreSQL.
   No subir la clave a Git, no incluirla en la base ni en los logs.
4. Volver a desplegar/reiniciar Odoo y actualizar los addons instalados,
   especialmente `steg_mail` y `steg_mail_send` si está instalado.
   No hay addons adicionales ni cambios sobre el contenido de los correos.
5. En Connection, introducir **IMAP password** y guardar. En caso de usar
   SMTP, configurar sus datos y **SMTP password**. Se pueden usar contraseñas
   diferentes; la clave maestra es la misma. Dejar el campo de contraseña
   vacío conserva la credencial existente. La contraseña nueva reemplaza
   la anterior y limpia el nombre de variable legacy correspondiente.
6. Pulsar Test IMAP y, si procede, Test SMTP authentication. Solo después de
   verificar las cuentas migradas, retirar las variables individuales
   `STEG_MAIL_SECRET_...` que ya no se utilicen.

Las cuentas existentes conservan su modo de variable de entorno si no se
introduce contraseña nueva. Se puede volver a dicho modo guardando un nombre
de variable legacy válido, lo que elimina la credencial cifrada de ese
protocolo. No se copian contraseñas ni variables secretas al duplicar un buzón.

### Protección y recuperación

- Se cifra y autentica el secreto antes de almacenarlo. Se vincula además
  al identificador de cuenta, protocolo, host, puerto, TLS y login. Para
  cambiar estos parámetros hay que introducir de nuevo la contraseña (o
  elegir explícitamente una variable legacy). Los cambios de buzón indexado
  mantienen sus restricciones anteriores.
- El descifrado solo se realiza en operaciones internas de correo autorizadas.
  Una clave ausente/incorrecta o una base no autorizada impide la conexión;
  no hay fallback ante un fallo de descifrado.
- No se almacenan contraseñas en texto claro en las tablas de STEG Mail.
  Evitar logs RPC/HTTP con cuerpos de petición, trazas de depuración y
  módulos de auditoría que registren valores de credenciales. TLS en el
  navegador y ante el proveedor sigue siendo imprescindible.
- El cifrado protege contra una copia aislada de PostgreSQL, no contra quien
  tenga acceso a la clave o controle el proceso de Odoo. Portainer y el
  servidor deben estar protegidos. La clave no se rota automáticamente;
  si se pierde o se reemplaza, hay que introducir nuevamente las contraseñas.
  No copiar la clave de producción a un clon ni habilitar su acceso a
  buzones reales. Mantener `STEG_MAIL_ALLOWED_DB` como barrera separada.

## v0.7.1 — corrección de instalación en Odoo 18

- Odoo 18 no admite relaciones Many2one con `ondelete="restrict"` a los
  modelos de metadatos `ir.model` e `ir.model.fields`. Se corrigen las cinco
  declaraciones de Chatter, Contactos y Reglas, incluidas las obligatorias.
- Las referencias obligatorias al modelo usan `cascade`; las referencias
  opcionales a campos usan `set null`. Una condición de afiliación que pierde
  su campo no coincide con ningún correo. No se modifican las protecciones de
  borrado de las relaciones a registros propios de STEG Mail.
- No se cambia el contenido de correos ni se añade ninguna funcionalidad.
  Actualizar el código, reiniciar Odoo y actualizar los addons instalados antes
  de volver a instalar los que fallaron. Se añade una prueba estática de
  compatibilidad con las restricciones de Many2one de Odoo 18; la instalación
  real en una base Odoo 18 aún debe verificarse.

## v0.7 — colaboración y productividad

Actualización de los siete addons existentes; no hay addons adicionales ni servicios externos.
La clasificación pertenece a la conversación de una cuenta, no a una ubicación IMAP
ni a todos los correos del mismo contacto. Los registros existentes quedan sin clasificar,
sin responsable y sin notas/etiquetas hasta que los usuarios actúen o lleguen correos nuevos.

### Etiquetas, notas, clasificación y favoritos (steg_mail)

- Los gestores de cada buzón pueden crear, renombrar, colorear y archivar etiquetas
  desde el icono de etiquetas del buzón. Cada catálogo es independiente; no se
  sincronizan etiquetas IMAP. Mover un correo no elimina su clasificación local.
  Las etiquetas archivadas se conservan en su historial, pero no se pueden añadir.
- Pulsar **Classify conversation** en el detalle o **Classify** en el listado para
  seleccionar conversaciones de una sola cuenta y añadir/quitar etiquetas, cambiar
  estado o responsable. Los responsables deben ser usuarios internos activos con
  pertenencia Editor/Manager y acceso al cliente. No se concede acceso al asignar.
  Los cinco estados son sin clasificar, pendiente, en trámite, esperando respuesta,
  resuelta. No hay un panel Kanban ni reparto automático de carga.
- Las notas son texto plano interno. Lectores autorizados las consultan y
  Editores/Managers escriben. El autor edita las suyas y un gestor puede retirar
  una nota; queda una marca de retirada sin el texto. No se copian al chatter,
  a la respuesta, a las plantillas ni a un archivo EML. En fusiones de conversaciones
  se unen las etiquetas y se mueven las notas; si chocan estados/responsables,
  se conserva el del registro canónico salvo que esté sin clasificar/sin asignar.
- Los favoritos son personales, guardan la búsqueda local actualmente aplicada
  (modo, cuenta, carpeta, texto, agrupación y filtros avanzados), se pueden
  reemplazar, ordenar y eliminar. No se guardan búsquedas remotas. Un favorito
  con cuenta/carpeta/etiqueta explícita que ya no está disponible falla sin
  ensanchar silenciosamente la búsqueda. El filtro por varias etiquetas usa OR.
  Los favoritos no son consultas Python/SQL arbitrarias.
- La selección para clasificación local es independiente de las operaciones
  masivas IMAP y no requiere tener habilitada la escritura remota.

### Firmas y presencia de respuesta (steg_mail_send)

- El compositor incluye selector de firma y gestor de firmas HTML personales
  por usuario/buzón y compartidas por buzón. Sólo gestores pueden editar las
  compartidas. Prioridad: selección expresa, personal predeterminada de esa
  cuenta, compartida predeterminada, firma original configurada en la cuenta,
  o sin firma. Las firmas se archivan, no se borran de correos anteriores.
- La firma es una sección separada del editor y se incorpora una única vez al
  final del cuerpo al construir el MIME (también en las respuestas, después
  del texto citado si éste sigue en el editor). La instantánea se guarda con el
  borrador y se publica en el historial autorizado del chatter junto con el
  cuerpo. Cambiar cuenta o firma no sobrescribe el texto ni las plantillas.
  Los borradores de v0.6.1 mantienen la firma que ya tuvieran dentro del cuerpo;
  se avisa de que debe retirarse manualmente antes de seleccionar una nueva.
  Los correos previamente programados no se reconstruyen ni cambian.
- Las respuestas/reply-all abiertas registran una presencia efímera privada por
  conversación, usuario y sesión (actualización cada 25 segundos, caducidad a los
  90 segundos). Se avisa de otros usuarios redactando y se comprueba de nuevo al
  encolar; el usuario puede decidir continuar. No es un bloqueo exclusivo ni
  detecta otros clientes de correo o el compositor nativo del chatter. No se
  comparte contenido del borrador y se limpia la presencia caducada por cron.

### Adjuntos y archivos EML (steg_mail)

- Botón de previsualización para PDF, PNG/JPEG/GIF/WebP y TXT/CSV (texto).
  Se comprueban tipo, firma binaria, tamaño y dimensiones de imágenes; máximo
  de 12 MB por previsualización, 512 KB para texto y límite de píxeles además
  del límite configurado de descarga del mensaje completo. El PDF se procesa
  con la biblioteca PDF.js incluida en Odoo 18, en canvas, sin enlaces,
  anotaciones, formularios ni evaluación dinámica. No se envían ficheros a
  terceros, ni se abren HTML/SVG activos. Office, OpenDocument, archivos
  comprimidos y formatos desconocidos sólo se descargan; no se instala un
  conversor de documentos. El visor PDF requiere validar el asset y su worker
  en la instalación real de Odoo y puede fallar en documentos incompatibles.
- Configurar **EML export** en cada cuenta: deshabilitado, editores/gestores
  (por defecto, coherente con la posibilidad de reenviar el original en v0.6),
  o todos los miembros. Esta política también se aplica a adjuntar el original
  al reenviar desde el cliente. Se devuelve el MIME completo tal como se obtuvo,
  con su hash comprobado si se conoce. No se exportan originales con cabeceras
  Bcc/Resent-Bcc o cabeceras no fiables, ni se inventan los datos faltantes.
  Un correo solamente almacenado como copia generada del chatter se identifica
  como tal en el nombre del archivo. Los mensajes sin MIME disponible no pueden
  exportarse. Ni las notas internas ni la clasificación se incluyen en el EML.

### Reglas locales (steg_mail_rules)

- Añadir/quitar etiquetas, asignar/quitar responsable y cambiar estado, con
  opciones de no sustituir un estado o responsable existentes por defecto.
  Se mantiene el orden de reglas, condiciones, simulación y primera operación
  MOVE terminal. Las acciones locales se procesan en ese orden y sin depender
  de la opción IMAP write. Si una regla también tiene acciones remotas y la
  escritura no está habilitada, se registran como omitidas. La cola valida
  permisos y destinos; los fallos remotos pueden generar resultados parciales
  o inciertos, nunca se repiten automáticamente operaciones remotas ambiguas.
  Se conservan las reglas anteriores y sólo se aplican a llegadas nuevas.
- Consultar el historial de ejecuciones para distinguir clasificación local y
  estado remoto. La simulación sigue mostrando coincidencias sin escribir datos.

### Actualizar desde v0.6.1

1. Hacer copia de seguridad de base y filestore. Actualizar el repositorio y
   los addons instalados a 18.0.0.7.0; si están los siete:
   ```bash
   odoo -d odoo_test_mail --addons-path=/path/odoo/addons,/path/this/repository -u steg_mail,steg_mail_partner,steg_mail_chatter,steg_mail_send,steg_mail_template,steg_mail_rules,steg_mail_notify --stop-after-init
   ```
2. Reiniciar Odoo y recargar los assets del navegador. La actualización crea los
   nuevos modelos y campos mediante el ORM. No modifica mensajes históricos,
   ni reenvía correo, ni reconstruye borradores o SMTP programados.
3. Revisar roles, etiquetas, firma predeterminada y política EML de cada cuenta.
   Probar dos usuarios simultáneos, revocación de permisos, exportación y vista
   previa, clasificación en lote y una regla sin escritura IMAP; comprobar
   plantilla, firma y publicación en chatter en ambos sentidos.
4. Pruebas ejecutadas: 72 Python de biblioteca estándar y 4 Node para las
   utilidades de destinatarios, además de sintaxis/archivos/manifiestos. Hay
   nuevos tests ORM para etiquetas, notas, favoritos, firma, presencia y reglas.
   No se ha ejecutado una instalación real de Odoo 18, PostgreSQL, assets OWL o
   correo IMAP/SMTP; los tests ORM se entregan preparados, no ejecutados.

## v0.6.1 — mantenimiento y optimización

**Sin addons nuevos, ni cambio de flujo de trabajo.** Actualización de los siete
manifiestos existentes. Se conserva el compositor separado del chatter, las
cuentas y sus permisos, las configuraciones, los índices de correo y las colas.

- **Sincronización**: los UID con cabecera malformada o incompleta quedan en una
  cola persistente por carpeta (hasta 2.000); ya no bloquean la indexación de
  mensajes posteriores. El reparto de los lotes prioriza nuevas llegadas sin
  abandonar el histórico ni los reintentos. Se limita el tamaño de las ventanas
  SEARCH cuando IMAP proporciona UIDNEXT; sin este dato se mantiene la consulta
  original. Una respuesta SEARCH ausente o inválida no equivale a carpeta vacía.
  La reconciliación completa diaria continúa. El contador de pendientes es una
  estimación mínima de la ventana actual, no un total global; los reintentos se
  muestran por separado. Sin purgas de correos ni cambios de UIDVALIDITY remotos.
- **Rendimiento local**: nuevos índices SQL específicos de listados y colas,
  agregaciones de conversaciones en dos consultas en lugar de una búsqueda por
  conversación, participantes creados en lote, recuento almacenado de adjuntos y
  resumen corto almacenado. No se cargan el cuerpo completo ni los adjuntos de los
  borradores para mostrar una lista; al descargar se decodifica sólo la parte
  seleccionada, comprobando la huella del mensaje completo.
- **IMAP de escritura**: reutilizar SELECT en un mismo buzón/carpeta/generación
  dentro del lote, sin saltarse la verificación de cada UID. No enviar STORE
  cuando el estado ya es el solicitado; confirmar flags después de escribir.
  Priorizar las carpetas destino tras MOVE. Sigue sin haber copia/borrado como
  alternativa a MOVE ni reintentos automáticos de escrituras inciertas.
- **Carpetas y cliente**: mostrar leído/destacado de la ubicación seleccionada,
  invalidar respuestas antiguas cuando cambian permisos o navegación, corregir
  recuperación de páginas vacías y restaurar agrupación al salir de selección.
- **Destinatarios y redacción**: búsqueda por contacto/afiliación más precisa,
  validación estricta de listas de direcciones (incluidas las malformadas que
  podían ignorarse), separación de destinatarios con nombres entre comillas,
  teclado y generación segura de tokens. Refrescar firma al cambiar de cuenta
  si el texto no se ha editado; conservar el contenido editado y avisar si no se
  cambia la firma. Los borradores existentes conservan datos y adjuntos.
- **Colas, reglas y avisos**: evitar bloquear otros buzones si el primero está
  ocupado; comprobar el sobre SMTP antes de enviar; recuperar estados de reglas
  interrumpidas como inciertos; reducir consultas al registrar notificaciones.
  Se mantiene el aislamiento de cada buzón y la protección de la base de pruebas.
- **Adjuntos**: aceptar literales BODYSTRUCTURE acotados y nombres RFC2231
  habituales; formatos ambiguos permanecen desconocidos y se confirman al leer
  el MIME completo. El índice no almacena los binarios.

### Actualizar desde v0.6

1. Respaldar la base de datos y el filestore; probar en Odoo Test sin autorizar
   el acceso a correo de producción.
2. Actualizar el código y los addons ya instalados, como en el comando de v0.6
   siguiente. La migración de envío rellena el campo de asunto de los borradores
   y colas existentes sin alterar sus datos. Los índices y campos almacenados
   requieren trabajo adicional durante la primera actualización; reservar una
   ventana de mantenimiento si hay un índice grande.
3. Reiniciar y recargar los assets. Revisar sincronización, búsqueda, lectura,
   adjuntos, acciones masivas, firma y plantillas, programación, chatter en ambos
   sentidos, reglas y notificaciones con un buzón de pruebas.
4. Validación en desarrollo: 64 pruebas unitarias Python y 4 JavaScript
   (`node --test tests/test_recipient_utils.mjs`), sintaxis y manifiestos. Se
   prepararon casos ORM adicionales para Odoo 18. No se ha ejecutado Odoo, su
   migración PostgreSQL, la interfaz OWL ni un servidor real; no hay mediciones
   comparativas de rendimiento de producción.

## Novedades de v0.6: productividad del cliente

**No se instala ningún addon nuevo.** Se amplían los módulos ya presentes; los siete manifiestos se versionan a 18.0.0.6.0. Los addons de chatter, plantillas, reglas y avisos mantienen sus funciones.

### Destinatarios (steg_mail_send / steg_mail_partner)

- Para, CC y CCO tienen selector con sugerencias por nombre, correo y número/identificador de afiliación aprobado, entrada manual, varias direcciones, chips eliminables, teclado y consulta con debounce. El texto introducido se conserva incluso si es inválido para que no se pierda silenciosamente.
- Configurar el número de afiliación en **Correo → Configuración → Affiliation profiles**: elegir el campo almacenado Char/Integer de la ficha (por ejemplo `numero_afiliado`), añadirlo a los campos aprobados y seleccionarlo como **Recipient identifier**. La relación con `res.partner` debe estar configurada si no es el propio contacto. Las búsquedas y etiquetas de perfil usan los permisos del usuario, no sudo sobre contactos/afiliación.
- Los contactos activos con una dirección válida pueden usarse como destinatarios; la búsqueda avanzada de historial también admite archivados. El envío exige eliminar direcciones duplicadas entre Para, CC y CCO; los borradores pueden conservarlas para corregirlas. Revisar cualquier correo ya programado en v0.5 que tuviera duplicados entre campos.
- No se cambia el motor de envío SMTP ni la publicación/captura del chatter; las plantillas siguen utilizando el destinatario establecido en Para.

### Acciones masivas y carpetas (steg_mail / steg_mail_send)

- Pulsar **Select** en el listado para ver mensajes individuales y marcar la página actual o filas concretas. Se admite un máximo de 100 mensajes por petición. Seleccionar una acción: leído/no leído, destacar/quitar destacado, mover a una carpeta, archivar o mover a Papelera.
- Se modifica **una única ubicación IMAP por mensaje**: la carpeta abierta si se está dentro de una, o una única ubicación remota cuando se usa la vista agregada. Si hay varias, el mensaje se omite y se pide seleccionar la carpeta. No se actúa sobre todos los correos de una conversación. Mover a una carpeta concreta exige una misma cuenta; Archive/Trash se resuelven por cuenta.
- En la pestaña SMTP and write synchronization de la cuenta, activar **Allow IMAP read/star flags and moves** y configurar las carpetas de archivo/papelera; deben ser reales y pertenecer al mismo buzón. Habilitar también su sincronización para que se vean los mensajes movidos. No se adivina el destino ni se elimina definitivamente correo.
- La cola privada de operaciones manuales registra estado de cada mensaje, propietario, ubicación UID/UIDVALIDITY y destino. El cron **STEG Mail: process manual bulk IMAP actions** está activo por defecto, maneja hasta 10 líneas del mismo buzón/lote por ejecución y requiere la autorización de base de datos. El icono de historial permite revisar resultados, incluidas omisiones iniciales, pendientes y operaciones inciertas. Los resultados persistentes se conservan 30 días; las omisiones al encolar se muestran en el diálogo de ese lote. Los permisos se revalidan antes de escribir.
- Un movimiento exige UID MOVE; no se usa COPY + DELETE, EXPUNGE ni CLOSE. Un trabajo interrumpido queda incierto y no se reintenta automáticamente. No se debe repetir hasta comprobar el correo en el servidor.
- Activar **Allow mailbox managers to create and rename folders** por cuenta además de IMAP write. Solo un usuario con rol manager explícito de esa cuenta podrá pulsar el icono de carpeta en su cabecera. Crear carpeta raíz o hija, renombrar un solo nivel preservando los IDs locales y descendientes confirmados por LIST. Las carpetas especiales o configuradas como Sent, Archive o Trash y sus ascendientes se protegen. Se usa modified UTF-7; no se admite eliminación de carpetas. Si LIST no confirma un cambio, verificar/discover antes de repetir. La carpeta nueva se habilita para indexación si es seleccionable; la indexación de carpetas ya existentes sigue dependiendo de su configuración.
- Los cambios de UIDVALIDITY tras un renombrado se detectan en la próxima sincronización; una operación individual verifica la generación antes de escribir. Si un servidor ejecuta RENAME pero se pierde la respuesta de confirmación, no es posible garantizar la conservación automática de los IDs locales: comprobar en el servidor y redescubrir.

### Búsqueda avanzada y rendimiento (steg_mail / steg_mail_partner)

- **Filters** abre búsqueda combinable por varias cuentas/carpetas autorizadas, remitente, Para/CC, asunto, texto en caché, intervalo de fechas (zona horaria del usuario y fecha final inclusiva), contacto/afiliado asociado, presencia/nombre/tipo MIME de adjuntos, tamaño, lectura, destacado, disponibilidad y enviado/no indexado como enviado. Las vistas agrupadas y paginación son compatibles. CCO no se indexa para búsquedas.
- La búsqueda avanzada opera sobre el índice local, incluyendo copias históricas; la búsqueda IMAP TEXT por carpeta sigue disponible de forma separada. No equivale a una búsqueda de texto completo de todo el servidor. No se añaden etiquetas/estados de trabajo internos en esta versión.
- El nuevo índice de adjuntos utiliza BODYSTRUCTURE en lotes de hasta 20 UIDs durante la rotación de flags. Es configurable por cuenta y no descarga archivos ni genera identificadores de partes descargables. Los resultados son estimaciones, confirmadas al leer el MIME completo. En v0.6 inicial, las respuestas no soportadas, literales IMAP o parámetros RFC2231 complejos permanecen desconocidos y se pueden completar al abrir el correo. Distinguir «sin adjuntos conocidos» y «desconocido». Se mantienen los metadatos aunque caduque la caché del cuerpo.
- En v0.6 inicial, la sincronización normal consulta UIDs posteriores al cursor persistente y realiza backfill histórico separado, con prioridad para nuevas llegadas y lotes acotados, sin adelantar el cursor a través de un FETCH incompleto. La reconciliación completa de UIDs se realiza cada 24 horas por carpeta, al cambiar la fecha inicial o la generación y al actualizar por primera vez. Las flags y ausencias se comprueban de manera rotativa en lotes; los borrados externos pueden tardar hasta esa revisión. La búsqueda inicial, el backfill y la reconciliación pueden seguir devolviendo listas grandes de UIDs, no se promete rendimiento constante en buzones muy grandes.
- Fallos completos de sincronización aplican espera incremental (hasta una hora, o el intervalo configurado si es mayor) y conservan los cursores. Las operaciones de escritura inciertas no se reintentan; se mantienen reglas y avisos para llegadas posteriores al baseline, sin generar eventos masivos sobre el histórico.

### Actualizar desde v0.5

1. Hacer copia de seguridad y actualizar el repositorio en `addons_path`. Utilizar primero la base de pruebas; un clon de producción debe seguir sin autorización de red hasta revisar cuentas/secretos y colas heredadas.
2. Actualizar los módulos **que ya estén instalados**; si están instalados los siete:

```bash
odoo -d odoo_test_mail --addons-path=/path/odoo/addons,/path/this/repository -u steg_mail,steg_mail_partner,steg_mail_chatter,steg_mail_send,steg_mail_template,steg_mail_rules,steg_mail_notify --stop-after-init
```

3. Reiniciar Odoo y recargar los assets del navegador. Configurar el identificador de afiliación, Archive/Trash, gestión de carpetas y revisar los crons. Las opciones de escritura de carpeta están desactivadas por defecto; no habilitar sin revisar permisos. La primera sincronización hace reconciliación completa; no borra el índice previo.
4. Probar con dos usuarios (lector y editor/manager) y un buzón de pruebas: búsqueda, destinatarios, flags, archivo/papelera, renombrado con subcarpetas, expiración del índice, regla y aviso tras llegada nueva, y correo desde/hacia chatter.
5. Se comprobaron pruebas de servicios Python sin Odoo, sintaxis Python/JS/XML y manifiestos. Los tests ORM de v0.6 se incluyen para ejecutar dentro de Odoo 18; no se han ejecutado aquí ni se ha probado el proveedor real, la interfaz OWL o el rendimiento con buzones de producción.

## Novedades de v0.5: redacción avanzada y automatización

Versiones 18.0.0.5.0. Actualizar los cuatro módulos anteriores e instalar los tres addons opcionales:

| Addon | Funciones |
| --- | --- |
| `steg_mail_send` (actualización) | Editor HTML nativo de Odoo 18, firma HTML opcional, mensajes multipart/alternative y envío programado |
| `steg_mail_template` | Plantillas personales, de buzón y compartidas, categorías, variables y previsualización |
| `steg_mail_rules` | Reglas de entrada por cuenta, condiciones AND/OR, simulación y registro de ejecuciones |
| `steg_mail_notify` | Preferencias personales, avisos dentro de Odoo y acceso al buzón |

### Editor HTML, firmas, borradores y programación

- El compositor utiliza el editor Wysiwyg de Odoo 18 (`html_editor`), con formato de texto, listas, tablas y enlaces. El servidor aplica una lista blanca HTML y CSS acotada; no conserva scripts, imágenes embebidas/remotas, formularios ni estilos arbitrarios. Los enlaces HTTP(S) y mailto admitidos se conservan en el mensaje enviado; el lector de correos sigue usando HTML inerte. El MIME incluye texto plano y HTML, con adjuntos sujetos a los límites de v0.4. El contenido seleccionado para el chatter nativo conserva el HTML seguro.
- En la cuenta se puede configurar una firma HTML opcional que prevalece sobre la firma de texto plano.
- En el compositor, pulsar Schedule email, seleccionar fecha y hora y confirmar Schedule. Se interpreta en la zona horaria configurada en el usuario de Odoo, se guarda en UTC y se rechazan fechas pasadas y horas ambiguas/inexistentes por el cambio horario.
- En Drafts and outbox, seleccionar Scheduled para editar, reprogramar, volver a borrador o cancelar un mensaje futuro. La cola utiliza revisión y bloqueo de registro para evitar modificar correos ya reclamados o vencidos. La cola existente sólo reclama mensajes que ya están vencidos o son inmediatos.
- El cron de salida sigue siendo el de v0.4 (requiere estar activo). El minuto exacto no es una garantía: la cola procesa un correo por ejecución y está sujeta al acceso al buzón, a la autorización de base de datos y a la configuración SMTP. Envíos inciertos no se reintentan automáticamente.

### Plantillas de respuesta

Desde el compositor pulsar Templates. Se pueden crear, editar, borrar, buscar y previsualizar plantillas, guardar el mensaje actual como plantilla o insertar una plantilla por delante del contenido ya redactado (conserva respuesta citada y firma). El asunto de una respuesta existente no se sobrescribe.

- Personal: sólo el autor puede ver y editar.
- Mailbox: miembros Editor/Manager autorizados para enviar desde ese buzón pueden utilizar y editar.
- Shared: cualquier usuario autorizado para enviar puede utilizar; sólo administradores de correo pueden crear/modificar/borrar.
- Variables fijas: `{{ contacto.nombre }}`, `{{ contacto.email }}`, `{{ usuario.nombre }}`, `{{ usuario.email }}`, `{{ cuenta.nombre }}`, `{{ cuenta.email }}`.
- Variables de afiliación: `{{ afiliado.<nombre_tecnico> }}` para campos aprobados, legibles y no ambiguos de los perfiles de v0.3. Existe alias `{{ afiliado.numero }}` si hay campo `numero_afiliado` y `{{ afiliado.sede }}` si existe `sede_id` (o campo de ese nombre). El diálogo muestra los disponibles para el destinatario. No depende de nombres técnicos inventados. Contacto y afiliación requieren un único To reconocido por dirección exacta. La previsualización avisa de variables sin resolver y bloquea la inserción hasta resolverlas. Los valores se escapan para HTML; no se evalúa código ni se permiten variables en atributos HTML. Si se cambia el destinatario después de insertar la plantilla, revisar el contenido: la plantilla ya está expandida como texto editable.
- Las plantillas son independientes de `mail.template` de Odoo; no alteran Mail Marketing ni el compositor nativo del chatter.

### Reglas automáticas

1. En Mail > Configuration > Mail accounts habilitar Allow IMAP read/star flags and moves y Enable automatic inbox rules. Deshabilitadas por defecto.
2. En Mail > Configuration > Automatic rules, crear una regla inactiva para esa cuenta. El propietario debe ser administrador de correo **y** Editor/Manager del buzón; la autorización se vuelve a revisar al ejecutar. Otro administrador puede desactivarla, no editarla en nombre del propietario.
3. Elegir prioridad, todas/cualquiera (AND/OR), condiciones por remitente/dominio/To/CC/asunto, contacto único reconocido (Equals yes/no) o campo aprobado de perfil de afiliación. En el caso de afiliación, seleccionar perfil y campo aprobado, y comparar con su valor visible (por ejemplo, estado de afiliación); no se presupone que todo contacto sea afiliado.
4. Seleccionar acciones: marcar leído/no leído, destacar/quitar destacado, mover a una carpeta distinta de INBOX de la misma cuenta o detener reglas. Sin borrado definitivo, respuestas automáticas ni etiquetas locales. Si coinciden varias reglas, se aplican por orden y la primera que mueva es terminal para el UID; las últimas flags encontradas antes de detenerse prevalecen.
5. Simular sobre los últimos 100 correos de INBOX indexados (se abre el listado de coincidencias, sin escritura). Activar después si el resultado es correcto. El cron **STEG Mail: process new Inbox rules** procesa los trabajos encolados; es local hasta ejecutar una acción IMAP explícita.
6. Consultar Rule execution history. Los trabajos se reclaman antes de ejecutar cambios remotos, validan UID y UIDVALIDITY y no repiten automáticamente movimientos inciertos. El proveedor debe soportar UID MOVE; no se hace COPY + DELETE. No se reprocesa el histórico al activar reglas.

### Notificaciones de nuevos mensajes

- Pulsar el icono de campana junto al encabezado del cliente y seleccionar los buzones de interés. La preferencia es personal y está desactivada por defecto.
- Los avisos salen dentro de cualquier aplicación de Odoo, agrupados por buzón. En el evento bus no viajan nombres de remitentes, asuntos ni datos de afiliación; el cliente consulta el número de avisos de buzones autorizados en servidor. El botón Open mailbox abre los mensajes de la cuenta (incluye los movidos por reglas).
- Se utiliza Odoo bus y una cola privada consumible una sola vez por usuario, con consulta de respaldo cada minuto. El aviso depende de la sincronización IMAP existente, no es IMAP IDLE ni una notificación push del móvil. Las notificaciones sobre mensajes sin leer de las últimas 24 horas se pueden recoger aunque se haya perdido la conexión; se elimina el registro de avisos después de 2 días.
- Reglas y avisos se disparan sobre UIDs nuevos de INBOX posteriores a la referencia de sincronización, no sobre importación histórica ni cambio de UIDVALIDITY. Se suprimen conservadoramente reindexaciones con el mismo Message-ID y tamaño (o huella de cabecera y tamaño) dentro del buzón. Esto evita muchas duplicaciones de movimientos ya indexados, pero no distingue de forma perfecta un UID nuevo movido desde una carpeta que nunca se indexó y puede omitir avisos si un remitente reutiliza identificadores. No se fusiona el contenido de mensajes por este criterio.

### Actualizar desde v0.4

1. Respaldar la base de pruebas y actualizar el repositorio en `addons_path`; reiniciar Odoo.
2. Actualizar `steg_mail,steg_mail_partner,steg_mail_chatter,steg_mail_send` (este último incorpora dependencia estándar `html_editor`).
3. Actualizar lista de Apps, quitar el filtro Apps e instalar `steg_mail_template,steg_mail_rules,steg_mail_notify`.
4. Recargar navegador. Verificar editor HTML, plantillas, programación, reglas simuladas y avisos con dos usuarios antes de producción.
5. Mantener el cron SMTP activo si se desea enviar; revisar cron IMAP. Activar reglas por cuenta explícitamente y configurar las preferencias personales. Mantener la protección de `STEG_MAIL_ALLOWED_DB`/secretos de v0.4.

```bash
odoo -d odoo_test_mail --addons-path=/path/odoo/addons,/path/this/repository -u steg_mail,steg_mail_partner,steg_mail_chatter,steg_mail_send --stop-after-init
odoo -d odoo_test_mail --addons-path=/path/odoo/addons,/path/this/repository -i steg_mail_template,steg_mail_rules,steg_mail_notify --stop-after-init
```

En v0.5 quedaban pendientes estados colaborativos, etiquetas, notas internas, responsables, guardado automático y búsqueda avanzada (esta última incorporada en v0.6). No se ha comprobado el editor, los assets OWL, el bus ni la ejecución real de las reglas en una instancia Odoo 18 desde este entorno.

## Novedades de v0.4: envío y chatter bidireccional

Instalar el addon **STEG Mail - Send and Synchronize** (`steg_mail_send`). Depende de los tres addons anteriores (`steg_mail`, `steg_mail_partner`, `steg_mail_chatter`). Los tres se versionan a 18.0.0.4.0.

### Cliente de correo y cola

- Redactar desde el propio cliente, responder, responder a todos, reenviar; destinatarios To/CC/CCO, texto plano, firma por cuenta, adjuntos subidos (hasta 10 y 5 MB en total). Los identificadores de respuesta se construyen desde la cabecera del mensaje original, no de texto introducido por el usuario; el reenvío permite adjuntar expresamente el original completo (.eml).
- Borradores personales persistentes y bandeja de salida: guardar, editar y cancelar borradores o correos todavía en cola. Solo el propietario con rol editor/manager y acceso al buzón puede modificarlos. El CCO nunca se incorpora a la copia MIME ni al chatter.
- La entrega SMTP se realiza en una cola independiente de Odoo, con TLS autenticado y contraseña cifrada desde v0.7.2 (o variable de entorno legacy). Se comprueba de nuevo la pertenencia al buzón y el permiso de publicación cuando se procesa el correo. El estado Sent indica aceptación por SMTP, no entrega final en el destino.
- La acción planificada reclama cada elemento de forma persistente **antes** de hacer SMTP; un envío interrumpido o incierto no se reintenta automáticamente. No volver a enviar sin comprobar el servidor y los destinatarios. Los envíos parciales quedan señalados como tales.
- Los enviados confirmados se conservan localmente (incluida la copia MIME y adjuntos, salvo CCO). Esta copia no caduca con la caché IMAP. Revisar la retención de datos y copias de seguridad. Si el proveedor no guarda enviados automáticamente, se puede seleccionar una carpeta y habilitar APPEND. No habilitar a la vez la copia automática del proveedor y APPEND, pues podría duplicar enviados. La deduplicación entre índice local y remoto utiliza exclusivamente contenido completo idéntico; si el proveedor modifica bytes, pueden quedar dos versiones.
- IMAP configurable: marcar leído/no leído, destacado/no destacado y mover una ubicación concreta a otra carpeta del mismo buzón. Verifica UIDVALIDITY y UID y exige soporte UID MOVE; no utiliza COPY + DELETE ni EXPUNGE. Para papelera, mover a una carpeta papelera existente. El destino se indexa en la siguiente sincronización; no hay borrado definitivo ni escritura automática por el mero hecho de leer.

### Chatter: compartir historial, no redactar desde el chatter

**Cliente → chatter:** el compositor sigue siendo independiente de Odoo mail.thread. Si se permite la publicación en la cuenta y en el tipo de documento, el cliente sugiere el documento enlazado desde la conversación o el único contacto coincidente con To. Si existe una sola sugerencia se selecciona de forma visible; se puede quitar, cambiar o buscar otro documento autorizado antes de enviar. Tras aceptación SMTP, crea una entrada real en la cronología habitual del chatter (entrada interna rotulada como email enviado, con asunto, remitente, To, CC y cuerpo). No ejecuta `message_post`, no envía de nuevo, no suscribe seguidores, ni genera notificaciones. Mantiene también la referencia privada de v0.3. No se publica CCO ni contenido binario de adjuntos; los nombres de adjuntos aparecen en el registro.

**Chatter → cliente:** cuando Odoo confirma un envío nativo de un documento permitido, el hook de `mail.mail` de Odoo 18 encola una copia del historial antes de que Odoo elimine su registro temporal; el cron de captura la incorpora a Enviados del buzón cuya dirección coincide de forma única con el From configurado en Odoo. No recablea las rutas de envío de Odoo ni vuelve a enviar ese correo. Se excluyen notas internas, notificaciones automáticas, mensajes de sistema, Discuss y Mail Marketing. No se importan correos históricos anteriores a la activación. La copia representa la comunicación del chatter, no necesariamente el MIME SMTP exacto, su envoltorio personalizado o todos los destinatarios si Odoo sólo confirma una parte del lote. Se incorporan los adjuntos binarios estáticos que caben en los límites. Se conserva localmente, sin APPEND de un MIME reconstruido. Si el servidor de Odoo reescribe el From, revisar el mapeo antes de habilitar.

**Permisos:** una entrada nativa del chatter la pueden leer los usuarios internos con acceso al documento, aunque no pertenezcan al buzón. Una copia de correo del chatter en Enviados la pueden leer todos los miembros del buzón, aunque no puedan abrir el documento. Estas dos transferencias se activan expresamente por cuenta **y** por tipo de documento; están desactivadas por defecto. El enlace de navegación sigue verificando ambos permisos. No habilitar transferencias en buzones/documentos confidenciales sin revisar sus ámbitos de acceso. Los mensajes de v0.3 enlazados sin enviar siguen siendo referencias privadas; no se vuelcan al chatter automáticamente.

### Actualizar desde v0.3

1. Hacer copia de seguridad; actualizar el repositorio y reiniciar Odoo. Actualizar los tres addons existentes `steg_mail,steg_mail_partner,steg_mail_chatter`.
2. Actualizar lista de Apps, quitar el filtro Apps si es necesario e instalar `steg_mail_send`. Recargar navegador.
3. En Mail > Configuration > Mail accounts > SMTP and write synchronization, marcar Enable SMTP sending, configurar host, puerto, TLS (465 implícito o 587 STARTTLS), login y contraseña SMTP (o nombre de variable legacy `STEG_MAIL_SECRET_...`). El proveedor STEG usa `steg-gal.correoseguro.dinaserver.com` como SMTP según la configuración facilitada anteriormente; comprobar los datos concretos del buzón. Probar autenticación con Test SMTP authentication; no envía correo.
4. Definir `STEG_MAIL_ALLOWED_DB` con el nombre exacto de la **base dedicada de pruebas** y la clave maestra específica del entorno (o la variable de secreto legacy). No habilitar secretos de producción en clones. No guardar contraseñas en Git.
5. Conceder rol Editor o Manager a los usuarios que puedan enviar. Activar la acción planificada **STEG Mail: deliver queued email** (desactivada al instalar). El cron procesa un correo por ejecución; el cron de captura de chatter está activo y sólo indexa capturas locales. El cron IMAP existente sigue siendo independiente.
6. Si se desea escribir en IMAP, habilitar Allow IMAP read/star flags and moves y revisar carpetas. Probar inicialmente sin APPEND con un buzón de pruebas.
7. Para sincronizar el chatter, habilitar las dos opciones de chatter de la cuenta y las correspondientes opciones de Mail > Configuration > Chatter documents en Contactos y otros tipos que interesen. Revisar los permisos y probar un correo de prueba en **cada sentido**. Para cliente → chatter verificar la sugerencia de documento antes de enviar. Para chatter → cliente, enviar desde el chatter normal de Odoo usando la dirección de la cuenta y esperar al cron de captura.
8. En Enviados del cliente se muestran las copias confirmadas, incluso si no tienen una ubicación IMAP. En Drafts and outbox se pueden consultar los estados y resultados del envío. Verificar que la entrada de chatter no ha generado otra entrega.

Alternativa CLI según vuestro despliegue (sin habilitar secretos en la base de pruebas):
```bash
odoo -d odoo_test_mail --addons-path=/path/odoo/addons,/path/this/repository -u steg_mail,steg_mail_partner,steg_mail_chatter --stop-after-init
odoo -d odoo_test_mail --addons-path=/path/odoo/addons,/path/this/repository -i steg_mail_send --stop-after-init
```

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
   - `STEG_MAIL_MASTER_KEY`: clave Fernet generada para este entorno (ver v0.7.2).
   - Opcional legacy: `STEG_MAIL_SECRET_TEST`, contraseña del buzón de pruebas, si se prefiere no almacenarla cifrada.
   No guardar secretos en Git ni reutilizar claves de producción en clones. Mantener el secreto restringido al proceso/contenedor.
3. Reiniciar el servicio para aplicar el entorno. Actualizar lista de Apps e instalar **STEG Mail**.
4. En Ajustes > Usuarios, asignar el grupo **Mailbox administrator** a la persona de configuración y **Mailbox user** a quienes consultarán correos. Incluso el administrador funcional necesita pertenencia explícita al buzón para consultar sus mensajes.
5. En Mail > Configuration > Mail accounts, crear una cuenta. Introducir los parámetros IMAP del proveedor, el login y la contraseña en **IMAP password**; si se usa modo legacy, introducir en su lugar el nombre de variable `STEG_MAIL_SECRET_TEST` (no su valor).
6. Añadir los usuarios autorizados. Pulsar Test IMAP y Discover folders. Revisar las carpetas seleccionadas, fecha inicial (90 días por defecto), frecuencia y límites.
7. Activar Sync enabled y pulsar Synchronize now. Repetir si quedan lotes pendientes. Entrar en Mail > Mailbox y abrir un mensaje.
8. Una vez comprobado, opcionalmente activar la acción planificada `STEG Mail: synchronize read-only mailboxes` (desactivada al instalar). Cada ejecución toma una cuenta; la frecuencia individual y el límite de carpetas pueden prolongar el intervalo real.

### Seguridad en Odoo Test

La variable `STEG_MAIL_ALLOWED_DB` es un permiso externo a la base: sin coincidencia exacta no habrá conexión IMAP (incluyendo pruebas, vistas previas, búsqueda remota y descargas). En un clon de producción no habilitarla ni copiar secretos. **Esto no borra el contenido ya indexado de un clon**: si se clona una base con correos y caché, revisar/sanitizar el clon y sus permisos antes de dar acceso a otras personas.
Las cuentas archivadas no sincronizan. Las cabeceras históricas se conservan aunque el mensaje desaparezca; no hay borrado automático de esas cabeceras. Las vistas previas caducan según el parámetro de la cuenta; los logs caducan a los 90 días. Los superusuarios técnicos siguen siendo privilegiados.
La autorización del cliente se restringe a la pertenencia explícita, incluso para el administrador de cuentas.

## Límites de la v0.5

- No incorpora todavía estados de colaboración, etiquetas, notas internas propias del cliente ni asignaciones. No envía desde el chatter del addon ni modifica la operativa nativa de envío de Odoo.
- El inventario UID de cada carpeta se consulta completo y las cabeceras/flags se actualizan por lotes. No es tiempo real. La bandeja unificada solo incluye carpetas identificadas como INBOX; Enviados solo las anunciadas por el servidor con el atributo especial Sent. Las demás siguen navegables individualmente.
- Leer en Odoo por sí solo no cambia la bandera IMAP. Se puede marcar explícitamente leído/no leído desde el cliente si se habilitó escritura en la cuenta.
- La búsqueda remota se limita a una carpeta concreta y a 100 resultados. Algunos proveedores no admiten CHARSET UTF-8 en SEARCH.
- La vista previa y la descarga de adjuntos requieren descargar temporalmente el mensaje íntegro y comprobar su tamaño. Se aplica el límite configurable de la cuenta (5 MB por defecto, máximo 20 MB). Mensajes más grandes no se descargan; la consulta parcial de adjuntos por MIME se deja para una optimización posterior. No hay previsualización activa de PDF/HTML ni apertura de enlaces de correo.
- Los metadatos de adjuntos se indexan al abrir el mensaje, no durante la sincronización inicial.
- La deduplicación entre ubicaciones es diferida hasta verificar el contenido completo. Si se mueve una comunicación no consultada, puede aparecer como otra entrada hasta verificar ambas copias. Las diferencias de bytes impiden fusionarlas por seguridad.
- El refresco de la interfaz consulta el índice local, no ejecuta la sincronización de todas las cuentas.
- No se ha instalado en un Odoo real ni conectado a un proveedor real desde el entorno de desarrollo.

## Validación

Pruebas del transporte, MIME, identificación de direcciones, SMTP, comandos IMAP, HTML, renderizado de variables y reglas (solo biblioteca estándar Python):
```bash
python3 -m unittest discover -s tests -v
```

Pruebas ORM/ACL preparadas para Odoo (requieren instalación real y base de datos de pruebas):
```bash
odoo -d odoo_test_mail --addons-path=/path/odoo/addons,/path/this/repository -i steg_mail,steg_mail_partner,steg_mail_chatter,steg_mail_send,steg_mail_template,steg_mail_rules,steg_mail_notify --test-enable --test-tags /steg_mail,/steg_mail_partner,/steg_mail_chatter,/steg_mail_send,/steg_mail_template,/steg_mail_rules,/steg_mail_notify --stop-after-init
```
Adaptar el comando y las rutas a la instalación. Ejecutar sin los secretos habilitados. Comprobar especialmente el arranque de assets OWL, actualización desde v0.1, acceso por buzón, adjuntos, agrupación, búsqueda remota y sincronización con un buzón dedicado antes de producción.

En v0.3 se añaden casos ORM de historial por contacto, direcciones duplicadas, referencias de chatter, respuestas indexadas futuras y revocación del acceso. Estas pruebas requieren Odoo 18; no se han ejecutado en el entorno de desarrollo. Comprobar manualmente los assets, perfiles reales de afiliación y el diálogo del chatter antes de producción.

Para v0.4 también se prepararon pruebas ORM de la entrada nativa del chatter sin doble envío, de la privacidad del CCO, de la visibilidad en Enviados y de captura de Odoo sin duplicación. Estas pruebas ORM no se pudieron ejecutar sin Odoo. Las pruebas unitarias no contactan con SMTP/IMAP real.

Las pruebas ORM de v0.5 cubren programación y revisión/cancelación, scopes de plantillas, backfill y trabajos de reglas, y opt-in/consumo de avisos. Requieren una instancia Odoo 18 y no se ejecutaron aquí.
