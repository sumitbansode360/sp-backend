#sp_master/apps.py
from django.apps import AppConfig


class SpMasterConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'sp_master'

    def ready(self):
        # Import audit module to register the model
        import sp_master.audit  # noqa: F401
