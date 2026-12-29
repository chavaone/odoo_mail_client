# STEG Mail — planificación e historial para Odoo 18 Community

La documentación de funcionamiento vigente es README.md. Las entradas anteriores son únicamente el historial del desarrollo; la versión actual requiere validación en una instalación limpia y una actualización de prueba.

## V0.1 (18.0.0.1.0): núcleo de consulta, implementado
- Cuentas IMAP con TLS; permisos por cuenta; descubrimiento y selección de carpetas.
- Índice local de cabeceras, UID/UIDVALIDITY, lectura de texto mediante PEEK, caché temporal, registro de sincronización.
- Menú y vistas nativas; sincronización remota estrictamente de solo lectura.
- Modelo de mensaje separado de sus ubicaciones IMAP y cabeceras de relación para futura vinculación con chatter.
- Protección de clones de producción. Pruebas sin correo real.

## V0.2 (18.0.0.2.0): interfaz e identidad estable, implementado para pruebas
- Cliente OWL de tres paneles integrado en web_responsive; carpetas, bandeja unificada, filtros, conversaciones.
- HTML sanitizado, imágenes remotas bloqueadas, adjuntos autorizados y descarga bajo demanda.
- Búsqueda remota IMAP por carpeta (hasta 100 resultados) y búsqueda local; conciliación diferida de movimientos/copias mediante hash del contenido completo.
- Identidad de conversación aislada por cuenta; no deduplicar exclusivamente por asunto/Message-ID.
- Elegir política compartida/personal de lectura y borradores antes de desarrollar escritura.

## V0.3 (18.0.0.3.0): afiliación y chatter (implementado para pruebas)
- steg_mail_partner: identificación de contactos y afiliación, historial filtrado por permisos, acceso desde ficha.
- steg_mail_chatter: vínculo manual a registros mail.thread autorizados; abrir correo desde documento y viceversa.
- Presentar referencias en chatter con componente que filtre por permisos del buzón y del documento; no copiar cuerpo/adjuntos a mail.message general.
- Asociación de conversaciones y nuevas respuestas, opcional y configurable por cuenta/modelo.
- Pruebas contra acceso indirecto, revocación de permisos, referencias huérfanas, reconocimiento de movimiento de correo.
- No notificar seguidores ni suscribirlos automáticamente. No envío todavía.

## V0.4 (18.0.0.4.0): SMTP y sincronización bidireccional (implementado para pruebas)
- Cola propia, envío, respuesta, responder a todos, reenvío, CC/CCO, borradores y firma.
- Identidades de envío autorizadas, copia en Sent sin duplicarla, tratamiento de entregas inciertas.
- Flags, movimientos y papelera con permisos y configuración por cuenta; sin eliminación definitiva por defecto.
- Redactar/responder siempre desde el cliente independiente. Publicar tras SMTP una entrada real en el chatter nativo del documento autorizado, con sugerencia de destino por conversación/contacto y posibilidad de no publicar. Sin reenvío ni notificación duplicada.
- Capturar los envíos nativos confirmados de Odoo a Enviados del cliente por identidad From y política de cuenta/modelo. No enviar desde el addon a través del chatter y no interceptar notificaciones automáticas ni Mail Marketing.
- Copias locales de enviados y APPEND opt-in para el cliente; el historial de envíos nativos de Odoo es una representación local, no una copia exacta del MIME de transporte. Sin borrado definitivo ni reintentos de entrega incierta.

## V0.5 (18.0.0.5.0): redacción avanzada y automatización (implementado para pruebas)
- Actualización de `steg_mail_send`: editor HTML Odoo 18, sanitización, MIME texto/HTML, firma HTML opcional, programación UTC con zona horaria, revisión y cancelación de envíos futuros.
- `steg_mail_template`: plantillas personales, por buzón y compartidas, categorías, variables restringidas de contacto/usuario/cuenta y afiliación mediante perfiles. Previsualización, inserción y gestión desde compositor.
- `steg_mail_rules`: reglas por buzón, AND/OR, prioridades, simulación, flags y movimiento IMAP, cola durable, auditoría de ejecuciones y control de permisos del propietario.
- `steg_mail_notify`: preferencias personales opt-in, avisos globales dentro de Odoo tras sincronización, Odoo bus con cola privada y comprobación de permisos.
- Sin acciones destructivas irreversibles ni reintentos de movimientos/envíos inciertos. No se ejecutan reglas sobre el histórico inicial.

## V0.6 (18.0.0.6.0): productividad y rendimiento (implementado para pruebas)
- Sin addons adicionales: núcleo, contactos y envío ampliados; conservar los siete módulos existentes.
- Autocompletado de Para/CC/CCO con contactos, identificadores aprobados de afiliación, chips y teclado.
- Selección de mensajes individuales, operaciones masivas con cola durable, flags, archivo, papelera y movimientos UID MOVE con permisos por cuenta.
- Búsqueda avanzada combinada sobre índice local, incluyendo estado desconocido de adjuntos, metadatos BODYSTRUCTURE y filtros por contacto.
- CREATE/RENAME IMAP opt-in para managers, protección de carpetas especiales y actualización de IDs locales tras confirmación.
- Cursores incrementales, backfill, reconciliación diaria, rotación de flags, espera ante errores y pruebas simuladas.

## V0.6.1 (18.0.0.6.1): mantenimiento y optimización
- Sin nuevos addons: estabilización de sincronización, recuperación de cabeceras fallidas y ventanas UID acotadas.
- Menos consultas por conversación, listas ligeras, adjuntos selectivos, índices y operaciones en lote.
- Mejora de destinatarios, firmas, navegación y colas; preservación de permisos y de la integración bidireccional del chatter.
- Pruebas unitarias adicionales y migración de asuntos de borradores. Validación real en Odoo y con proveedor IMAP/SMTP aún pendiente.

## V0.7 (18.0.0.7.0): colaboración y productividad (implementada para pruebas)
- Etiquetas por buzón, notas internas, estados y responsables mínimos en conversaciones; clasificación individual/masiva con permisos.
- Favoritos personales de búsqueda local y nuevos filtros de clasificación.
- Firmas HTML personales/compartidas por buzón con instantánea en borrador y presencia temporal de reply/reply-all.
- Previsualización local segura de PDF, imagen raster y texto; exportación EML autorizada con originales diferenciados de copias del chatter.
- Reglas de clasificación local independientes de escritura IMAP; preservación de la cola y de los controles de permisos.
- Sin cambios de dependencias ni nuevos addons. Validación Odoo/PostgreSQL/OWL y proveedor real pendiente.

## V0.8 (18.0.0.8.0): lector, IMAP, redacción y productividad (implementada para pruebas)
- Reúne las mejoras de cliente previstas en v0.8 y v0.9, sin recordatorios, posponer, nuevos atajos ni integraciones externas.
- HTML sanitizado enriquecido, CID, carga HTTPS explícita, impresión, cabeceras y ZIP.
- Archivo, papelera, Junk, copia, arrastre de mensajes, lectura automática opcional, restauración y carpetas favoritas.
- Diagnóstico, sincronización y conciliación manual, sondeo del índice, indexación limitada de cuerpos.
- Compositores múltiples, autoguardado privado, imágenes CID, firmas con logo, avisos y deshacer antes de SMTP.
- Búsqueda remota multicarpetas paginada, operadores, historial de sesión y filtro por conversación.
- Fijar, silenciar, listas, acción rápida, ejecución manual de reglas sobre histórico reciente.
- La sincronización IMAP de borradores privados se reserva para una futura política de privacidad; no se incluye un índice persistente ilimitado. Límites y configuración en README.
- Validación real de actualización, OWL, LibSass y proveedor pendiente.

## V1.0: estabilización
- Pruebas reales con proveedor de correo de STEG, concurrencia, rendimiento y recuperación de errores.
- Pruebas de instalación/actualización en Odoo 18 y traducción gallega/castellana.
- Revisión de permisos de documentos, adjuntos, búzones y chatter, y del entorno de pruebas.
- Documentación de despliegue, copia de seguridad, retención y desconexión.

La v0.6 amplía la productividad y sincronización sin alterar el principio de un compositor independiente y un historial compartido con el chatter. Queda pendiente instalar y validar las versiones dentro de Odoo 18 y con un proveedor IMAP real.


## V0.7.1 (18.0.0.7.1): corrección de instalación
- Corregir Many2one a metadatos de Odoo en Chatter, Contactos y Reglas.
- Las condiciones de afiliación con referencias ausentes no coinciden con ningún correo.
- Prueba de regresión estática en todos los addons; instalación Odoo real pendiente.


## V0.7.2 (18.0.0.7.2): almacenamiento cifrado de contraseñas
- Introducción de contraseñas IMAP y SMTP desde la ficha de cuenta y modelo privado de credenciales Fernet.
- Una clave maestra por entorno, campos de entrada sin almacenamiento ni lectura de contraseña, cifrado vinculado a cuenta/protocolo/conexión.
- Compatibilidad con secret variables legacy, protección de base autorizada y ausencia de fallback si falla el descifrado.
- Pruebas independientes de cifrado y transporte; casos ORM/formulario/ACL preparados para validar en Odoo 18.


## V0.7.3 (18.0.0.7.3): limpieza para instalaciones nuevas
- Un único sistema de credenciales cifradas IMAP/SMTP; eliminar campos, variables individuales y resolutores antiguos.
- Un único gestor de firmas personales y compartidas, sin firma incrustada de versiones de desarrollo.
- Eliminar scripts de migración, renderizador de previsualización y analizadores duplicados, campos sin uso y adaptadores obsoletos.
- Mantener protecciones de acceso, base autorizada, deduplicación, historial y comportamiento IMAP seguro. Pruebas actualizadas con clave generada y cuentas ficticias.
- No se garantiza actualización de bases creadas con versiones de desarrollo anteriores. Instalar en una base limpia.


## V0.7.4 (18.0.0.7.4): corrección de carga del buzón OWL
- Definir la clase del indicador de estado como clase estática, manteniendo su estado dinámico; la herencia de gestión de carpetas vuelve a localizar el elemento antes del renderizado.
- Pruebas sobre los XPath de las extensiones locales y su aplicación combinada, no solo sobre sintaxis XML.


## V0.7.5 (18.0.0.7.5): lector y clasificación contextual
- Cuatro columnas, panel contextual plegable, contactos/documentos/adjuntos/notas fuera del cuerpo.
- Conversaciones cronológicas con despliegue bajo demanda y total de mensajes indexados del hilo en cada fila agrupada.
- Clic secundario, selección de rango y múltiple, estados y responsables rápidos; etiquetas y operaciones IMAP seguras mediante las RPC existentes.
- Regresión del contrato del contador, acceso por buzón y XPath de addons opcionales. Validación con Odoo 18 real pendiente.

## V0.7.6 (18.0.0.7.6): corrección de compilación SCSS
- Evitar las funciones numéricas `min()` de LibSass con argumentos CSS no numéricos o unidades incompatibles en menú contextual y panel lateral responsive.
- Pruebas de regresión de las declaraciones y compilación del SCSS cuando LibSass está disponible. Sin cambios de esquema.

## V0.7.7 (18.0.0.7.7): historial de un contacto
- Incluir `views` explícito en la acción de historial devuelta por RPC al cliente OWL, sin alterar el dominio ni los permisos del historial.
- Pruebas de contrato de acción y de acceso por buzón. Sin cambios de esquema.

## V0.7.8 (18.0.0.7.8): lista compacta y clasificación por arrastre
- Asunto destacado, sin extractos ni avatares de relleno; fotos reales de contactos con coincidencia única y permisos.
- Casillas permanentes y selección común para acciones por lote; configuración personal de la vista.
- Unificación del panel contextual y arrastre de etiquetas con ámbito de buzón.
- Incluye la corrección v0.7.7, sin cambios de esquema.

## V0.8.1 (18.0.0.8.1): unión manual de conversaciones
- Unión de hilos en el mismo buzón desde selección múltiple y menú contextual, incluida selección temporal entre carpetas y páginas.
- Confirmación con conversación principal, conservación de mensajes, identificadores, notas, etiquetas, preferencias y referencias.
- Permisos Editor/Manager, bloqueo de cuenta y comprobación de IDs de hilo ante reagrupación concurrente. Sin cambios de esquema ni escritura IMAP.
