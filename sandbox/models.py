from django.db import models


class Sample(models.Model):
    """Synthetic local fixtures, deliberately separate from future member data."""

    code: models.SlugField[str, str] = models.SlugField(primary_key=True)
    label: models.CharField[str, str] = models.CharField(max_length=80)
