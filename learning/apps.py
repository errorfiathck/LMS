from django.apps import AppConfig
class LearningConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "learning"

    def ready(self):
        import learning.schema  # noqa: F401
        import learning.signals  # noqa: F401
