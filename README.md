# STEG Mail / Odoo Mail Client

Cliente de correo para **Odoo 18 Community — v0.8.1 (18.0.0.8.1)**. Licencia AGPL-3.0.

Proyecto en fase de pruebas. Incluye una migración de la restricción de trabajos
de reglas de v0.7 a v0.8; aún no se ha validado una actualización real en Odoo.
Realizar copia de seguridad y actualizar todos los addons instalados primero
en una base de pruebas. Consulte [ROADMAP.md](ROADMAP.md) para el historial.

## Novedades de la v0.8.1

- Unión manual de conversaciones del mismo buzón: seleccionar dos o más
  hilos mediante las casillas y usar **Unir conversaciones** en el menú
  contextual o en Acciones. Si están en distintas páginas o carpetas,
  usar **Elegir conversación para unir**, navegar al segundo hilo y
  pulsar **Unir con la conversación elegida**. Cancelar elimina esa
  selección temporal.
- Elegir la conversación principal en el diálogo de confirmación, que
  muestra asunto, remitente, fecha, estado y responsable. Solo pueden
  ejecutar la unión editores y gestores con pertenencia explícita al
  mismo buzón. Si la agrupación cambia mientras el diálogo está abierto,
  la operación se rechaza; refrescar y volver a seleccionar.
- Se conserva cada mensaje y ubicación original; se unifican los
  identificadores conocidos para agrupar respuestas futuras, etiquetas,
  notas, preferencias y enlaces de conversación. El estado y responsable
  de la principal prevalecen cuando están establecidos; en caso contrario,
  se adoptan los valores existentes de los otros hilos en orden de ID.
  La unión es compartida e irreversible (no hay separación manual), sin
  escritura IMAP ni ampliación de permisos. Los enlaces de conversación
  existentes pasan a abarcar el hilo completo.
- No se añaden campos ni tablas. Actualizar los addons instalados y
  recargar los assets antes de probar.

## Novedades de la v0.8 (incluye las mejoras previstas para v0.9)

- Lector HTML con tablas, estilos de texto y enlaces seguros, imágenes CID
  raster autorizadas, imágenes HTTPS externas bloqueadas hasta autorización
  expresa (la carga directa puede informar al remitente de la lectura),
  impresión, cabeceras técnicas conforme a política EML y descarga ZIP.
- Bandejas de archivo, papelera, correo no deseado, borradores, pendientes
  de envío y programados. Arrastrar mensajes al destino del mismo buzón,
  UID COPY, restauración a Inbox, marcar conversación completa (hasta 100
  mensajes elegibles). Lectura automática opcional, solo sobre una ubicación
  inequívoca. Favoritos de carpetas y orden de cuentas/favoritos por navegador.
- Diagnóstico de sincronización, sincronización inmediata por cuenta y
  conciliación manual por gestores; sondeo local de actualización cada
  45 segundos cuando la interfaz no está ocupada. Borrado de carpetas vacías
  no especiales y sin subordinadas: desactivado por defecto, requiere gestor,
  comprobación de nombre exacto y SEARCH ALL inmediatamente antes de DELETE.
  IMAP no garantiza atomicidad de esa comprobación frente a otro cliente.
  No se permite expurgar mensajes.
- Hasta tres compositores independientes minimizables; guardado automático cada
  12 segundos de borradores editados, adjuntos por arrastre, imágenes raster
  pegadas o insertadas como CID y logotipos PNG/JPEG de firma hasta 8,5 KB.
  Límite de adjuntos configurable (1–20 MB, 10 archivos); avisos de adjunto
  olvidado y opcionalmente de destinatarios externos; deshacer envío
  configurable (0–60 segundos, por defecto 10) antes de reclamar la cola SMTP.
  Los borradores son privados en Odoo; no se sincronizan con Drafts de IMAP.
- Búsqueda remota IMAP TEXT paginada (30 por página, hasta cinco carpetas
  de un buzón). Búsqueda local por cuerpo en caché, nombre de adjunto y
  operadores: from:, to:, subject:, body:, filename:, after: y before:
  (fechas YYYY-MM-DD inclusivas), has:attachment, is:unread, is:read,
  is:starred. Se admiten valores entre comillas. Historial de sesión
  (10 consultas), resaltado de texto simple en la lista y filtro dentro
  de la conversación (cabeceras y cuerpos ya abiertos).
  Indexación de cuerpo reciente opt-in, hasta dos mensajes por carpeta
  y pasada, con retención y límite de descarga existentes; no es un índice
  persistente de todos los cuerpos del servidor.
- Conversaciones fijadas en una vista propia y silenciadas para avisos dentro
  de Odoo, preferencias personales, identificación de listas por List-Id y
  enlace de baja explícito. Acción rápida configurable aplicada a los mensajes
  visibles seleccionados. Ejecución manual de una regla sobre los últimos
  100 mensajes de Inbox, una vez por pareja regla/ubicación, sin repetir
  trabajos pendientes o inciertos.
- Sin recordatorios, posposición, nuevos atajos ni integraciones nuevas
  con otros módulos Odoo. Compatible con los siete addons existentes.

## Novedades de la v0.7.8

- Lista compacta sin fragmentos del cuerpo ni menú de tres puntos, con asunto
  destacado y remitente/destinatario secundario. Las fotos reales de contactos
  aparecen únicamente con `steg_mail_partner`, coincidencia única de correo
  y acceso de lectura; si no hay foto, no se reserva espacio.
- Casillas siempre presentes y selección de página; un único lote para acciones
  locales e IMAP. Clic secundario, Mayús+F10 o el botón Acciones de la selección.
- El engranaje permite escoger mensajes individuales o conversaciones como
  vista predeterminada, con preferencia local por usuario/base/navegador.
  Los favoritos conservan su propia vista y la búsqueda remota no se agrupa.
- Arrastrar una etiqueta de la barra lateral hasta una fila la añade a su
  conversación; si la fila está seleccionada, se aplica a todo el lote del
  mismo buzón. Se mantiene la comprobación de permisos del servidor.
- Diseño común de adjuntos, contactos, documentos, notas y acciones IMAP en
  el panel derecho. Sin nuevos campos ni cambios de esquema.

## Corrección de la v0.7.7

- La acción de historial de correo de un contacto incluye explícitamente las
  vistas de lista y formulario para que el cliente OWL pueda abrirla desde
  una llamada RPC directa. Se conserva el filtro de buzones autorizados.

## Corrección de la v0.7.6

- Compatibilidad SCSS con LibSass de Odoo 18: se sustituyen las llamadas
  a `min()` con unidades CSS heterogéneas por límites de anchura/altura
  y una regla responsive equivalentes. Sin cambios en el esquema de datos.

## Novedades de la v0.7.5

- Lector de cuatro columnas en pantallas amplias: buzones, lista, conversación y
  panel contextual (contactos, documentos Odoo, adjuntos y notas internas).
  El panel se puede cerrar; en pantallas estrechas se abre bajo demanda.
- Una fila por conversación en las vistas locales agrupadas, con el total
  de mensajes canónicos indexados del mismo buzón, incluso si algunos están
  en otra carpeta o son del historial local. El filtro sigue determinando qué
  conversación aparece y qué mensaje representa la fila. Los mensajes se
  ordenan cronológicamente y se despliegan dentro del lector bajo demanda;
  los detalles y botones de respuesta corresponden al mensaje activo.
- Menú contextual por clic secundario (en v0.7.8, también mediante las
  acciones de la selección o Mayús+F10). Ctrl/Cmd+clic selecciona filas; Mayús+clic selecciona
  un rango. Clic secundario en una fila seleccionada actúa sobre ese lote;
  fuera de él actúa solo sobre la fila pulsada. Las etiquetas, responsables,
  estados y notas son de conversación y no alteran el correo remoto.
- Si está instalado `steg_mail_send` y la escritura IMAP está habilitada,
  el menú ofrece leído/no leído, estrella, mover, archivar y papelera.
  En vista agrupada esas operaciones afectan **solo al mensaje visible de
  cada fila**, no a los miembros ocultos del hilo; elegir Mensajes individuales en configuración para
  elegir mensajes concretos o usar las acciones de ubicación del panel
  contextual. Se conserva la cola segura de IMAP, la comprobación de permisos
  y ubicación única y la confirmación de los movimientos.
- La agrupación utiliza Message-ID, In-Reply-To y References, dentro de cada
  cuenta, nunca una coincidencia de asunto. Solo incluye correo ya indexado;
  la búsqueda remota explícita continúa mostrando mensajes individuales.
  El lector conserva el límite de 100 mensajes recientes y el seleccionado.

Desde v0.7.4, esta revisión no introduce campos ni cambios de esquema.
Actualizar todos los addons STEG Mail instalados y recargar los assets
del navegador en una instancia de pruebas antes de desplegar.

## Módulos

| Addon | Funciones |
| --- | --- |
| `steg_mail` | Cuentas, permisos, sincronización IMAP de solo lectura, cliente OWL, conversaciones, búsquedas, clasificación, favoritos, adjuntos y EML |
| `steg_mail_partner` | Contactos, afiliación, identificación, historial y destinatarios |
| `steg_mail_chatter` | Referencias privadas de correos y conversaciones en documentos Odoo |
| `steg_mail_send` | SMTP independiente, editor HTML, borradores, firmas, programación, escritura IMAP opt-in e historial bidireccional del chatter |
| `steg_mail_template` | Plantillas personales y compartidas con variables |
| `steg_mail_rules` | Reglas de entrada y cola de acciones locales/remotas |
| `steg_mail_notify` | Notificaciones personales de correo nuevo |

Los módulos opcionales se instalan según las necesidades. Sus dependencias
figuran en los manifiestos.

## Instalación limpia

1. Clonar el repositorio en una ruta de `addons_path`. Instalar Python
   `cryptography` si no está disponible en el entorno de Odoo.
2. Generar en un entorno seguro una clave Fernet aleatoria:

   ```bash
   python3 -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
   ```

3. En el servicio Odoo (Portainer/Compose), configurar únicamente:

   ```yaml
   environment:
     STEG_MAIL_MASTER_KEY: "clave_fernet_generada"
     STEG_MAIL_ALLOWED_DB: "nombre_exacto_base"
   ```

   Usar una clave y un buzón de pruebas independientes de producción. No
   introducir secretos reales en Git, logs ni ejemplos de configuración.
4. Volver a desplegar Odoo, actualizar Apps e instalar los addons deseados
   en una base limpia. Asignar **Mailbox administrator** a la persona que
   configura las cuentas y **Mailbox user** a quienes usen el cliente.
5. En Mail > Configuration > Mail accounts, crear una cuenta. Configurar
   host, puerto, TLS (993 implícito o el STARTTLS que indique el proveedor),
   login y **IMAP password**. Guardar.
6. Añadir los usuarios autorizados y roles Reader/Editor/Manager.
   Pulsar **Test IMAP** y **Discover folders**; revisar las carpetas
   seleccionadas, fecha inicial (90 días por defecto), frecuencia y límites.
7. Activar **Sync enabled**, pulsar **Synchronize now**, repetir si quedan
   lotes pendientes. Entrar en Mail > Mailbox y abrir un mensaje.
8. Activar la acción planificada de sincronización IMAP si se requiere
   sincronización automática (desactivada al instalar). Cada ejecución toma
   una cuenta; la frecuencia individual y el límite de carpetas pueden
   prolongar el intervalo real.

### Credenciales y seguridad

- IMAP y SMTP tienen contraseñas independientes, cifradas y autenticadas con
  Fernet en un modelo privado de PostgreSQL, sin ACL de usuario. Los campos
  de formulario son de escritura: no almacenan ni devuelven la contraseña.
  La casilla indica si existe una credencial cifrada. Dejar el campo vacío
  conserva la existente; introducir un valor la sustituye.
- La credencial se vincula a cuenta, protocolo, host, puerto, TLS y login.
  Para cambiar estos parámetros hay que introducir de nuevo la contraseña.
  Cambiar el buzón remoto de una cuenta ya indexada requiere una nueva cuenta.
  Los cambios de parámetros/credenciales se coordinan con el bloqueo del buzón.
- El descifrado se hace solamente en operaciones internas autorizadas. Una
  clave incorrecta, ausente o un nombre de base no autorizado impide conectar.
  No hay una segunda ruta de autenticación ni una contraseña de respaldo.
- Guardar copia segura de la clave maestra separada de las copias de PostgreSQL.
  Si se pierde o se reemplaza, hay que introducir nuevamente las contraseñas;
  no hay rotación automática. El cifrado protege contra acceso aislado a la
  base, no contra quien controle el proceso de Odoo o tenga la clave.
- Evitar logs RPC/HTTP con cuerpos de petición, trazas de depuración y
  auditorías que registren valores de credenciales. TLS sigue siendo esencial.
- No habilitar la base de producción ni reutilizar su clave en un clon. La
  barrera de base autorizada no elimina correos ni caché ya copiados:
  revisar/sanitizar también la información y los permisos del clon.
- Incluso el administrador funcional requiere pertenencia explícita al
  buzón para consultar mensajes. La administración técnica de Odoo sigue
  siendo privilegiada. Los buzones archivados no sincronizan.

## Cliente e índice de correo

- Interfaz de cuatro paneles OWL, bandeja de entrada unificada, carpetas/subcarpetas,
  enviados, no leídos, destacados, conversaciones y paginación.
- Agrupación por Message-ID, References e In-Reply-To dentro de una cuenta,
  nunca solo por asunto. Reconciliación de mensajes por SHA-256 del MIME
  completo; conservar ubicaciones y referencias de mensajes fusionados.
- Texto y HTML enriquecido sanitizado con lista blanca de atributos y estilos;
  sin formularios ni scripts, enlaces seguros e imágenes raster CID; imágenes
  externas HTTPS solo tras autorización expresa de carga.
- Búsqueda local combinada por cuentas, carpetas, remitente, Para/CC, asunto,
  texto en caché, fechas, contacto/afiliado, adjuntos, tamaño, lectura,
  destacado, disponibilidad, enviados, estado, etiqueta y responsable.
  CCO no se indexa. Búsqueda remota IMAP TEXT paginada en hasta cinco carpetas del mismo buzón;
  algunos proveedores no admiten CHARSET UTF-8.
- Las cabeceras históricas se conservan aunque el mensaje desaparezca;
  las vistas previas caducan según la cuenta y los logs a los 90 días.
  Refrescar la interfaz consulta el índice local, no sincroniza todas las cuentas.
- Sincronización incremental por UID/UIDVALIDITY, reparto de lotes entre
  nuevas llegadas, histórico y reintentos, cola persistente de cabeceras
  fallidas (hasta 2.000), reconciliación diaria y rotación acotada de flags.
  Las ventanas SEARCH se acotan si el servidor proporciona UIDNEXT.
  La primera búsqueda y la reconciliación pueden devolver listas grandes.
  Los pendientes son una estimación mínima, no un total global. Fallos
  completos aplican espera incremental. No hay eventos masivos sobre histórico.
- El índice de adjuntos usa BODYSTRUCTURE en lotes de hasta 20 UIDs,
  configurable por cuenta. Acepta literales acotados y nombres RFC2231;
  metadatos ambiguos permanecen desconocidos hasta leer el MIME completo.

### Etiquetas, notas, clasificación y favoritos

- Etiquetas por buzón creadas/renombradas/archivadas por sus gestores.
  Clasificación de conversaciones individual o masiva (misma cuenta), estados
  sin clasificar, pendiente, en trámite, esperando respuesta y resuelta,
  responsable Editor/Manager con acceso explícito. Asignar no concede acceso.
- Notas internas de texto plano: lectores las consultan, editores/gestores
  escriben, autores editan y gestores retiran. No se incluyen en correos,
  chatter, plantillas ni EML. Las fusiones preservan etiquetas/notas y
  priorizan estado/responsable del registro canónico.
- Favoritos personales de búsqueda local (vista, cuenta, carpeta, texto,
  agrupación y filtros). Los criterios inaccesibles no amplían la búsqueda.
  El filtro por varias etiquetas usa OR. No se guardan búsquedas remotas.

### Adjuntos y archivos EML

- Descarga autenticada bajo demanda, sin adjuntos públicos ni almacenamiento
  persistente de binarios IMAP; requiere descargar y verificar temporalmente
  el MIME completo (5 MB por defecto, máximo configurable 20 MB).
- Previsualización PDF (PDF.js de Odoo 18, canvas), PNG/JPEG/GIF/WebP y TXT/CSV;
  comprobación de tipo, firma binaria, tamaño (12 MB por previsualización,
  512 KB texto) y dimensiones de imágenes. No se abre HTML/SVG activo ni se
  envían documentos a servicios externos. Office/ODF/ZIP solo descarga.
  Validar assets y worker PDF en una instalación real.
- Política EML por buzón: deshabilitada, editores/gestores (por defecto)
  o todos los miembros; también se aplica al reenviar el original.
  Entrega MIME original disponible, con comprobación de huella si existe.
  No exportar cabeceras Bcc/Resent-Bcc o no fiables. Las copias reconstruidas
  del chatter se identifican como tales, sin inventar datos faltantes.

## Contactos y afiliación

- Identificación por dirección completa de remitente, Para y CC, sin confundir
  puntos o alias +. Se excluye la dirección propia. Coincidencias ambiguas
  (incluidos archivados) no generan asociación automática. Una dirección no
  acredita la identidad del remitente.
- Panel de contactos, acceso a ficha, vinculación explícita e historial en
  contacto, siempre filtrado por los buzones autorizados.
- En Mail > Configuration > Affiliation profiles, elegir `res.partner` o
  modelo persistente con Many2one almacenado a contacto. Elegir hasta 15 campos
  aprobados; seleccionar como **Recipient identifier** el número de afiliación
  almacenado Char/Integer si se desea buscarlo. Se respetan permisos del usuario
  sobre registros y campos. No depende directamente de `steg_afiliacion`.
- Autocompletado de destinatarios Para, CC y CCO por nombre, email e identificador
  autorizado, chips, teclado y entrada manual. El envío exige eliminar
  duplicidades de direcciones entre campos; no se descarta texto inválido.

## Envío, firmas y programación

- En la cuenta, pestaña **SMTP and write synchronization**, activar SMTP,
  configurar host, puerto (465 implícito o 587 STARTTLS), login y
  **SMTP password**. Probar autenticación; no envía ningún correo.
- Redacción, reply/reply-all, reenvío, CC/CCO, borradores privados,
  editor Wysiwyg de Odoo, HTML sanitizado y alternativas MIME texto/HTML.
  Los enlaces HTTP(S) y mailto admitidos se conservan al enviar, así como
  imágenes raster embebidas CID; no imágenes externas en el HTML saliente. Programar en hora local del usuario (almacenamiento UTC),
  revisar y cancelar trabajos futuros según estado y revisión.
- Gestor de firmas HTML personales y compartidas por buzón. Solo gestores
  pueden crear/editar/archivar compartidas. Prioridad: selección expresa,
  predeterminada personal, predeterminada compartida, sin firma.
  La firma se guarda como instantánea separada del cuerpo; se introduce una
  sola vez al serializar el MIME. Los borradores y trabajos programados
  conservan su instantánea aunque la firma se edite o archive.
- Avisos de redacción simultánea reply/reply-all: presencia privada por
  conversación, usuario y sesión; ping cada 25 segundos y caducidad a los 90.
  No es un bloqueo ni detecta otros clientes o el compositor nativo.
- Cola SMTP propia con TLS autenticado, permisos reevaluados, validación
  de destinatarios y sobre. Estado Sent significa aceptación SMTP, no entrega
  final. No se reintenta automáticamente una entrega incierta.
- Copia local de enviados con MIME sin cabeceras CCO. Si el proveedor no
  guarda enviados, seleccionar carpeta Sent y habilitar APPEND expresamente.
  No activar APPEND y copia automática simultáneamente. La deduplicación
  exige bytes idénticos; las modificaciones del proveedor pueden producir
  entradas separadas. Revisar la retención de copias locales.

### Escritura IMAP y carpetas

- Activar **Allow IMAP read/star flags and moves** y configurar carpetas
  Archive/Trash reales del buzón; habilitar su sincronización.
  La lectura automática solo modifica flags si se activa expresamente.
- Acciones individuales y masivas (máximo 100 mensajes por petición):
  leído/no leído, destacado, mover, archivar, papelera. Operar sobre una
  ubicación IMAP por mensaje; las ubicaciones ambiguas se omiten.
  La cola durable revalida permisos, UID y UIDVALIDITY, procesa por lotes y
  conserva historial 30 días. No se repiten escrituras inciertas sin revisar.
- UID MOVE y UID COPY explícito, nunca COPY+DELETE, EXPUNGE ni CLOSE. No hay
  borrado definitivo de mensajes.
  Reutilizar SELECT por carpeta/generación y confirmar flags tras cambios.
- Activar además **Allow mailbox managers to create and rename folders**
  para gestionar carpetas. Proteger especiales, destinos configurados
  y sus ascendientes; preservar IDs locales de carpetas renombradas cuando
  LIST lo confirma. Si la respuesta se pierde, verificar antes de repetir.
  La eliminación de carpetas vacías requiere una habilitación separada.

## Chatter

Referencias privadas: autorizar modelos persistentes con chatter en
Mail > Configuration > Chatter documents. Botón Emails en documentos y
panel de documentos en el lector. Vincular mensaje o conversación (incluye
respuestas futuras); lectura del documento y pertenencia al buzón, escritura
del documento y rol Editor/Manager para modificar referencias.
Activar historial automático de contactos tanto en la política como en la cuenta.

Con el módulo de envío, dos transferencias independientes opcionales:

- **Cliente → chatter:** el compositor sigue siendo independiente de Odoo
  mail.thread. Si la cuenta y política autorizan publicación, el usuario
  elige el documento. Tras aceptación SMTP se crea una entrada real en la
  cronología sin reenvío, notificación de seguidores, CCO ni binarios de
  adjuntos. Se conserva la referencia privada.
- **Chatter → cliente:** se captura el envío nativo confirmado de documentos
  permitidos; se incorpora a Enviados de la cuenta cuyo From coincide de
  forma única. Excluir notas internas, notificaciones automáticas, sistema,
  Discuss y Mail Marketing. No redirigir envío del chatter ni reconstruir
  histórico. La representación local no garantiza MIME SMTP exacto, y se
  limita a destinatarios/adjuntos disponibles; no APPEND de copias reconstruidas.

Las transferencias están desactivadas por defecto y requieren activación en
**cuenta y tipo de documento**. El mensaje publicado sigue los permisos del
documento, la copia en Enviados los del buzón: revisar confidencialidad antes
de habilitar. Las referencias privadas no publican mensajes por sí solas.

## Plantillas, reglas y notificaciones

- Plantillas reutilizables con categoría, alcance personal/por buzón/
  compartido, previsualización e inserción. Variables de contacto, usuario,
  buzón y perfiles aprobados; sin expresiones Python arbitrarias.
- Reglas por buzón con orden, condiciones AND/OR de remitente, dominio, Para,
  CC, asunto, contacto reconocido y afiliación. Simulación sin escritura,
  marcas/flags, mover, etiquetas, estado y responsable. No sobrescribir
  clasificación existente por defecto; aplicar en orden y parar si se
  selecciona stop o se alcanza MOVE terminal. Acciones locales independientes
  de la escritura IMAP. Cola con auditoría y revisión de permisos de propietario. Aplicación manual
  sobre los últimos 100 mensajes de Inbox mediante confirmación.
- Avisos de correo nuevo opt-in por usuario/buzón, cola privada con Odoo bus
  y consulta periódica para reconexiones; solo llegadas nuevas posteriores
  a baseline. No se notifican correos iniciales ni se concede acceso al buzón.

## Validación

Pruebas de servicios independientes, sin Odoo ni conexión real
(requieren Python, `cryptography` y `lxml`):

```bash
python3 -m unittest discover -s tests -v
node --test tests/*.mjs
```

La prueba de herencia OWL verifica los selectores XPath contra las plantillas
fuente y aplica las extensiones locales en orden de dependencias. Las clases
dinámicas no se consideran clases estáticas durante la herencia. Esto no
sustituye a la prueba de renderizado de OWL en Odoo.

Pruebas ORM/ACL, formulario y permisos preparadas para Odoo 18 (adaptar
rutas y ejecutar en base exclusiva de pruebas, sin secretos reales):

```bash
odoo -d odoo_test_mail --addons-path=/path/odoo/addons,/path/this/repository -i steg_mail,steg_mail_partner,steg_mail_chatter,steg_mail_send,steg_mail_template,steg_mail_rules,steg_mail_notify --test-enable --test-tags /steg_mail,/steg_mail_partner,/steg_mail_chatter,/steg_mail_send,/steg_mail_template,/steg_mail_rules,/steg_mail_notify --stop-after-init
```

Los tests ORM crean contraseñas ficticias cifradas con una clave temporal;
no necesitan variables con contraseñas reales. No se ha ejecutado Odoo
real en el entorno de desarrollo. Comprobar instalación limpia, assets OWL,
permisos por buzón, perfiles de afiliación, sincronización con buzón dedicado,
envío SMTP y chatter bidireccional antes de producción.
