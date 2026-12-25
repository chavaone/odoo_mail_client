# STEG Mail — planificación para Odoo 18 Community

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

## V0.5: colaboración y plantillas
- steg_mail_collaboration: estados de conversación, etiquetas y notas internas. No asignaciones ni actividades en alcance inicial.
- steg_mail_template: plantillas personales, por buzón y compartidas; variables con permisos; firmas.
- Mantener notas fuera de toda respuesta externa y de los seguimientos generales.

## V1.0: estabilización
- Pruebas reales con proveedor de correo de STEG, concurrencia, rendimiento y recuperación de errores.
- Pruebas de instalación/actualización en Odoo 18 y traducción gallega/castellana.
- Revisión de permisos de documentos, adjuntos, búzones y chatter, y del entorno de pruebas.
- Documentación de despliegue, copia de seguridad, retención y desconexión.

La v0.4 incorpora `steg_mail_send` para envío, escritura IMAP configurable y sincronización de envíos con el chatter habitual, sin usar el chatter como compositor del cliente. Queda pendiente instalar y validar las versiones dentro de Odoo 18 y con un proveedor IMAP real.
