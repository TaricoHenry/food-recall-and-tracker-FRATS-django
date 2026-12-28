from django.db import models
from django.urls import reverse

from core.models import CodedModel


class ActiveQuerySet(models.QuerySet):
    def active(self):
        return self.filter(is_active=True)


class Supplier(CodedModel):
    CODE_PREFIX = "SUP"
    name = models.CharField(max_length=160, unique=True)
    contact_name = models.CharField(max_length=120, blank=True)
    phone = models.CharField(max_length=40, blank=True)
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    is_active = models.BooleanField("active", default=True)
    objects = ActiveQuerySet.as_manager()

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.code} {self.name}"

    def get_absolute_url(self):
        return reverse("supplier_detail", args=[self.pk])


class Product(models.Model):
    sku = models.CharField("SKU", max_length=40, unique=True)
    name = models.CharField("product name", max_length=160, db_index=True)
    unit = models.CharField("unit of measure", max_length=30, help_text="For example: cases, bags, kg")
    storage_notes = models.TextField(blank=True, help_text="How the product must be stored")
    expiry_required = models.BooleanField("expiry date required", default=True)
    is_active = models.BooleanField("active", default=True)
    objects = ActiveQuerySet.as_manager()

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.sku} {self.name}"

    def get_absolute_url(self):
        return reverse("product_detail", args=[self.pk])


class Location(CodedModel):
    CODE_PREFIX = "LOC"
    name = models.CharField(max_length=120, unique=True)
    address = models.TextField(blank=True)
    is_active = models.BooleanField("active", default=True)
    objects = ActiveQuerySet.as_manager()

    class Meta:
        ordering = ["name"]
        verbose_name = "warehouse location"

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("location_detail", args=[self.pk])


class Customer(CodedModel):
    CODE_PREFIX = "CUST"
    name = models.CharField("business name", max_length=160, db_index=True)
    contact_name = models.CharField(max_length=120, blank=True)
    phone = models.CharField(max_length=40)
    email = models.EmailField(blank=True)
    delivery_address = models.TextField()
    delivery_notes = models.TextField(blank=True)
    is_active = models.BooleanField("active", default=True)
    objects = ActiveQuerySet.as_manager()

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.code} {self.name}"

    def get_absolute_url(self):
        return reverse("customer_detail", args=[self.pk])
