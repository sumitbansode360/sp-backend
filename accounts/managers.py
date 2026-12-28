
from django.contrib.auth.models import UserManager
from django.contrib.auth.password_validation import validate_password


class SoftDeleteManager(UserManager):

    def get_queryset(self):
        if hasattr(self.model, "is_deleted"):
            return super().get_queryset().filter(is_deleted=False)
        return super().get_queryset()

    def with_deleted(self):
        return super().get_queryset()

    def deleted_only(self):
        if hasattr(self.model, "is_deleted"):
            return super().get_queryset().filter(is_deleted=True)
        return super().get_queryset().none()

    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError("Email address is required.")

        email = self.normalize_email(email.strip()).lower()

        # Always populate Django's required username field using email.
        extra_fields.pop("username", None)

        user = self.model(
            email=email,
            username=email,
            **extra_fields
        )

        if password:
            validate_password(password, user)
            user.set_password(password)
        else:
            user.set_unusable_password()

        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError("Email address is required.")

        if not password:
            raise ValueError("Password is required for superusers.")

        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)

        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")

        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")

        return self.create_user(
            email=email,
            password=password,
            **extra_fields
        )
