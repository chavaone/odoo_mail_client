# STEG Mail / Odoo Mail Client

Aplicación de correo para Odoo 18 Community. **Primer desarrollo: v0.1 de pruebas (18.0.0.1.0)**.
Consulte [ROADMAP.md](ROADMAP.md) para el plan, incluida la integración con chatter.

## Qué hace la v0.1

* Cuentas IMAP con TLS verificado (TLS implícito o STARTTLS).
* Autorización explícita de usuarios internos por cuenta, con rol reservado para futuras funciones.
* Descubrimiento de carpetas; INBOX y Sent si el proveedor anuncia la carpeta especial; las demás se activan manualmente.
* Indexación local de cabeceras, UID y UIDVALIDITY, estados de lectura y destacado, detección de desapariciones, búsquedas básicas.
* Vista de mensajes de Odoo y carga manual de vista previa en texto plano, sin marcar leído remotamente.
* Registro y caché configurable; contraseñas exclusivamente en el entorno del servidor.
* No hay comandos de escritura IMAP ni SMTP; el cron de sincronización se instala inactivo.

## Instalación en una base desechable de pruebas

1. Clonar este repositorio en una ruta que forme parte de `addons_path`. El directorio del addon debe llamarse `steg_mail`.
2. En un buzón de pruebas que no contenga comunicaciones reales, facilitar al contenedor Odoo variables de entorno (por Portainer, compose o equivalente):
   - `STEG_MAIL_ALLOWED_DB`: nombre **exacto** de la base autorizada.
   - `STEG_MAIL_SECRET_TEST`: contraseña del buzón de pruebas.
   No introducir contraseñas en Odoo ni Git. No reutilizar estas variables en un entorno reconstruido desde producción. Mantener el secreto restringido al proceso/contenedor.
3. Reiniciar el servicio para aplicar el entorno. Actualizar lista de Apps e instalar **STEG Mail**.
4. En Ajustes > Usuarios, asignar el grupo **Mailbox administrator** a la persona de configuración y **Mailbox user** a quienes consultarán correos. Incluso el administrador funcional necesita pertenencia explícita al buzón para consultar sus mensajes.
5. En Mail > Configuration > Mail accounts, crear una cuenta. Introducir los parámetros IMAP del proveedor, el login y el **nombre** de variable `STEG_MAIL_SECRET_TEST` (no su valor).
6. Añadir los usuarios autorizados. Pulsar Test IMAP y Discover folders. Revisar las carpetas seleccionadas, fecha inicial (90 días por defecto), frecuencia y límites.
7. Activar Sync enabled y pulsar Synchronize now. Repetir si quedan lotes pendientes. En Mail > Messages quitar o cambiar los filtros si es necesario y abrir un mensaje; Load text preview descarga únicamente la vista previa.
8. Una vez comprobado, opcionalmente activar la acción planificada `STEG Mail: synchronize read-only mailboxes` (desactivada al instalar). Cada ejecución toma una cuenta; la frecuencia individual y el límite de carpetas pueden prolongar el intervalo real.

### Seguridad en Odoo Test

La variable `STEG_MAIL_ALLOWED_DB` es un permiso externo a la base: sin coincidencia exacta no habrá conexión IMAP (incluyendo pruebas y vistas previas). En un clon de producción no habilitarla ni copiar secretos. **Esto no borra el contenido ya indexado de un clon**: si se clona una base con correos y caché, revisar/sanitizar el clon y sus permisos antes de dar acceso a otras personas.
Las cuentas archivadas no sincronizan. Las cabeceras históricas se conservan aunque el mensaje desaparezca; no hay borrado automático de esas cabeceras. Las vistas previas caducan según el parámetro de la cuenta; los logs caducan a los 90 días. Los superusuarios técnicos siguen siendo privilegiados.

## Limitaciones intencionadas

- Sin interfaz OWL, sin gestión SMTP o adjuntos, sin cambios de carpetas/flags desde Odoo, sin chatter ni integración de afiliación en esta versión.
- El índice se actualiza por lotes de cabeceras y flags, pero el inventario UID de cada carpeta se consulta completo. No es tiempo real. Conviene empezar por pocas carpetas y un histórico reducido.
- Se evita duplicar una misma ubicación (carpeta, UIDVALIDITY, UID). Si se mueve un correo a otra carpeta, se conserva la ubicación anterior como no disponible y se indexa una nueva entrada; no se fusiona por Message-ID sin verificar su identidad. Esto se resolverá antes de vincular al chatter.
- La vista previa se descarga en tamaño limitado (5 MB por defecto), representa texto plano máximo de 120.000 caracteres, omite adjuntos, no carga imágenes remotas y no muestra HTML activo. La búsqueda local por contenido solo incluye vistas previas descargadas.
- Roles editor/gestor no habilitan cambios remotos en v0.1. Las operaciones de gestión se incorporarán en v0.4.
- No se ha instalado en un Odoo real ni conectado a un proveedor real desde el entorno de desarrollo.

## Validación

Pruebas del transporte (solo biblioteca estándar Python):
```bash
python3 -m unittest discover -s tests -v
```

Pruebas ORM/ACL preparadas para Odoo (requieren instalación real y base de datos de pruebas):
```bash
odoo -d odoo_test_mail --addons-path=/path/odoo/addons,/path/this/repository -i steg_mail --test-enable --test-tags /steg_mail --stop-after-init
```
Adaptar el comando y las rutas a la instalación. Ejecutar sin los secretos habilitados. Comprobar los casos de acceso, revocación, UID/UIDVALIDITY, copia de base de datos y sincronización con un buzón dedicado antes de producción.
