{
    "name": "STEG Mail - Reply Templates",
    "summary": "Private, mailbox and shared rich-text response templates with safe variables",
    "version": "18.0.0.8.1",
    "author": "STEG",
    "license": "AGPL-3",
    "category": "Productivity",
    "depends": ["steg_mail_send"],
    "assets": {"web.assets_backend": [
        "steg_mail_template/static/src/templates.js", "steg_mail_template/static/src/templates.xml",
    ]},
    "installable": True,
    "application": False,
}
