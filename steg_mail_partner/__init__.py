from . import models


def post_init_hook(env):
    # Existing indexed headers only. No IMAP connection or remote write.
    Message = env["steg.mail.message"].sudo()
    while True:
        batch = Message.search([("steg_mail_participants_indexed", "=", False)], order="id", limit=500)
        if not batch:
            break
        batch._steg_mail_index_participants()
