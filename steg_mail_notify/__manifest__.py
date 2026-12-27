{
    "name": "STEG Mail - New Mail Notifications",
    "summary": "Opt-in new Inbox notifications through the Odoo bus with private per-user preferences",
    "version": "18.0.0.7.5",
    "author": "STEG",
    "license": "AGPL-3",
    "category": "Productivity",
    "depends": ["steg_mail", "bus"],
    "assets": {"web.assets_backend": [
        "steg_mail_notify/static/src/notify.js", "steg_mail_notify/static/src/notify.xml",
    ]},
    "installable": True,
    "application": False,
}
