from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    """Only indexed metadata; never connect to IMAP during module upgrade."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    Message = env["steg.mail.message"]
    while True:
        batch = Message.search([("thread_id", "=", False)], order="id", limit=500)
        if not batch:
            break
        batch._assign_threads()
