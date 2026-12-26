"""Isolated test credentials for freshly created accounts in every addon."""
import os
from unittest.mock import patch

from cryptography.fernet import Fernet
from odoo.tests import TransactionCase


class EncryptedMailCase(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Real credentials are never needed by ORM tests. Connection-enabled
        # tests must explicitly authorize their DB and use simulated transports.
        env = patch.dict(os.environ, {
            "STEG_MAIL_MASTER_KEY": Fernet.generate_key().decode("ascii"),
            "STEG_MAIL_ALLOWED_DB": "",
        })
        env.start()
        cls.addClassCleanup(env.stop)
