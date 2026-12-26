{
    "name": "STEG Mail - Chatter",
    "summary": "Private references between mail messages, conversations and Odoo documents",
    "version": "18.0.0.7.3",
    "author": "STEG",
    "license": "AGPL-3",
    "category": "Productivity",
    "depends": ["steg_mail", "mail"],
    "data": [
        "security/ir.model.access.csv", "views/chatter_configuration.xml", "data/default_policy.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "steg_mail_chatter/static/src/document_panel.js",
            "steg_mail_chatter/static/src/document_panel.xml",
            "steg_mail_chatter/static/src/chatter_dialog.js",
            "steg_mail_chatter/static/src/chatter_dialog.xml",
            "steg_mail_chatter/static/src/chatter_patch.js",
            "steg_mail_chatter/static/src/chatter_patch.xml",
        ],
    },
    "post_init_hook": "post_init_hook",
    "installable": True,
    "application": False,
}
