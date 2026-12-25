{
    "name": "STEG Mail - Contacts and Affiliation",
    "summary": "Email participants, authorized contact history and configurable affiliation profiles",
    "version": "18.0.0.3.0",
    "author": "STEG",
    "license": "AGPL-3",
    "category": "Productivity",
    "depends": ["steg_mail", "contacts"],
    "data": [
        "security/security.xml", "security/ir.model.access.csv",
        "views/partner_views.xml", "views/profile_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "steg_mail_partner/static/src/partner_panel.js",
            "steg_mail_partner/static/src/partner_panel.xml",
        ],
    },
    "post_init_hook": "post_init_hook",
    "installable": True,
    "application": False,
}
