from decimal import Decimal
import math

from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


class UserManager(BaseUserManager):
    """Custom manager for email-based User authentication."""

    use_in_migrations = True

    def _create_user(self, email, password, **extra_fields):
        if not email:
            raise ValueError('An email address is required.')
        email = self.normalize_email(email).lower()
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', False)
        extra_fields.setdefault('is_superuser', False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        if extra_fields.get('is_staff') is not True:
            raise ValueError('Superuser must have is_staff=True.')
        if extra_fields.get('is_superuser') is not True:
            raise ValueError('Superuser must have is_superuser=True.')
        return self._create_user(email, password, **extra_fields)


class User(AbstractUser):
    """Custom User model authenticating via unique email and hashed password (C1 / NFR2)."""

    username = None
    email = models.EmailField(unique=True)

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = []

    objects = UserManager()

    def save(self, *args, **kwargs):
        if self.email:
            self.email = self.email.strip().lower()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.email


class Profile(models.Model):
    """User profile storing personal details (FR4, FR5)."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='profile')
    full_name = models.CharField(max_length=150, blank=True, default='')
    phone = models.CharField(max_length=30, blank=True, default='')

    def update_profile(self, full_name, phone=''):
        """Encapsulated method to update profile fields."""
        self.full_name = (full_name or '').strip()
        self.phone = (phone or '').strip()
        self.save(update_fields=['full_name', 'phone'])
        return self

    def __str__(self):
        return self.full_name or self.user.email


class PersonalItem(models.Model):
    """
    Abstract base model demonstrating Abstraction, Inheritance, and Polymorphism.
    Subclasses (Appointment, Task, Event) must override get_summary() and get_item_type().
    """

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='%(class)ss')
    title = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True

    def get_summary(self):
        """Polymorphic interface: returns a human-readable summary of the item."""
        raise NotImplementedError('Subclasses of PersonalItem must implement get_summary().')

    def get_item_type(self):
        """Polymorphic interface: returns the item type label."""
        raise NotImplementedError('Subclasses of PersonalItem must implement get_item_type().')

    def update_details(self, title):
        """Shared encapsulated helper to update the item's title."""
        cleaned_title = (title or '').strip()
        if not cleaned_title:
            raise ValidationError('Title cannot be empty.')
        self.title = cleaned_title
        self.save(update_fields=['title'])
        return self

    def __str__(self):
        return f'{self.get_item_type()}: {self.title}'


class Appointment(PersonalItem):
    """Scheduled appointment with start/end validation (BR1) and overlap detection (BR2)."""

    start_datetime = models.DateTimeField()
    end_datetime = models.DateTimeField()

    class Meta:
        ordering = ['start_datetime']

    def clean(self):
        super().clean()
        if self.start_datetime and self.end_datetime:
            start_local = (
                timezone.localtime(self.start_datetime)
                if timezone.is_aware(self.start_datetime)
                else self.start_datetime
            )
            end_local = (
                timezone.localtime(self.end_datetime)
                if timezone.is_aware(self.end_datetime)
                else self.end_datetime
            )
            if self.end_datetime <= self.start_datetime:
                raise ValidationError('End time must be after start time.')
            if start_local.date() != end_local.date():
                raise ValidationError('Appointment start and end must be on the same date.')

    def check_conflict(self, user_appointments):
        """
        Return a list of appointments that overlap with this appointment (BR2).
        Overlap condition: start1 < end2 and start2 < end1. Ignores self.pk on update.
        """
        conflicts = []
        for appt in user_appointments:
            if self.pk is not None and appt.pk == self.pk:
                continue
            if self.start_datetime < appt.end_datetime and appt.start_datetime < self.end_datetime:
                conflicts.append(appt)
        return conflicts

    def get_summary(self):
        start_str = self.start_datetime.strftime('%Y-%m-%d %H:%M')
        end_str = self.end_datetime.strftime('%H:%M')
        return f'{self.title} ({start_str} - {end_str})'

    def get_item_type(self):
        return 'Appointment'


class Task(PersonalItem):
    """User task with priority, encapsulated status transitions (STD1), and conflict checks (BR10)."""

    class Priority(models.TextChoices):
        LOW = 'Low', 'Low'
        MEDIUM = 'Medium', 'Medium'
        HIGH = 'High', 'High'

    class TaskStatus(models.TextChoices):
        TO_DO = 'To Do', 'To Do'
        IN_PROGRESS = 'In Progress', 'In Progress'
        DONE = 'Done', 'Done'

    due_datetime = models.DateTimeField()
    priority = models.CharField(
        max_length=10,
        choices=Priority.choices,
        default=Priority.MEDIUM,
    )
    status = models.CharField(
        max_length=15,
        choices=TaskStatus.choices,
        default=TaskStatus.TO_DO,
    )

    class Meta:
        ordering = ['due_datetime']

    def update_status(self, new_status):
        """Encapsulates valid status transitions per STD1."""
        if new_status not in self.TaskStatus.values:
            raise ValidationError(f'Invalid task status: {new_status}')
        self.status = new_status
        self.save(update_fields=['status'])
        return self

    def check_conflict(self, user_appointments):
        """
        Return a list of appointments conflicting with this task's due_datetime (BR10).
        Conflict condition: appointment.start_datetime <= task.due_datetime <= appointment.end_datetime.
        """
        conflicts = []
        for appt in user_appointments:
            if appt.start_datetime <= self.due_datetime <= appt.end_datetime:
                conflicts.append(appt)
        return conflicts

    def get_summary(self):
        due_str = self.due_datetime.strftime('%Y-%m-%d %H:%M')
        return f'{self.title} [Priority: {self.priority}, Status: {self.status}, Due: {due_str}]'

    def get_item_type(self):
        return 'Task'


class Event(PersonalItem):
    """Calendar event supporting one or more in-app reminder notifications (BR5)."""

    event_datetime = models.DateTimeField()

    class Meta:
        ordering = ['event_datetime']

    def get_summary(self):
        event_str = self.event_datetime.strftime('%Y-%m-%d %H:%M')
        return f'{self.title} ({event_str})'

    def get_item_type(self):
        return 'Event'


class Goal(models.Model):
    """Personal goal with encapsulated 0-100% progress and automatic status transitions (BR4, STD2)."""

    class GoalStatus(models.TextChoices):
        ACTIVE = 'Active', 'Active'
        COMPLETED = 'Completed', 'Completed'

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='goals')
    title = models.CharField(max_length=200)
    progress = models.FloatField(
        default=0.0,
        validators=[MinValueValidator(0.0), MaxValueValidator(100.0)],
    )
    status = models.CharField(
        max_length=15,
        choices=GoalStatus.choices,
        default=GoalStatus.ACTIVE,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def update_progress(self, value):
        """
        Validate 0 <= value <= 100, update progress, and transition status
        to Completed when progress == 100, otherwise Active (STD2).
        """
        try:
            numeric_value = float(value)
        except (TypeError, ValueError) as exc:
            raise ValidationError('Progress must be a number between 0 and 100.') from exc

        if not math.isfinite(numeric_value) or numeric_value < 0 or numeric_value > 100:
            raise ValidationError('Progress must be between 0 and 100.')

        self.progress = numeric_value
        self.status = (
            self.GoalStatus.COMPLETED if self.progress == 100 else self.GoalStatus.ACTIVE
        )
        self.save(update_fields=['progress', 'status'])
        return self

    def __str__(self):
        return f'{self.title} ({self.progress:.0f}% - {self.status})'


class Budget(models.Model):
    """Budget period with spending calculations and threshold/exceeded status (BR6, BR8, STD3)."""

    class BudgetStatus(models.TextChoices):
        NORMAL = 'Normal', 'Normal'
        THRESHOLD_REACHED = 'Threshold Reached', 'Threshold Reached'
        BUDGET_EXCEEDED = 'Budget Exceeded', 'Budget Exceeded'

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='budgets')
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.01'))],
    )
    start_date = models.DateField()
    end_date = models.DateField()
    category = models.CharField(max_length=100, blank=True, default='')
    threshold = models.FloatField(
        default=80.0,
        validators=[MinValueValidator(0.0), MaxValueValidator(100.0)],
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-start_date']

    def clean(self):
        super().clean()
        if self.amount is not None and self.amount <= 0:
            raise ValidationError('Budget amount must be greater than 0.')
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValidationError('End date must be on or after start date.')
        if self.threshold is not None and (self.threshold < 0 or self.threshold > 100):
            raise ValidationError('Threshold must be between 0 and 100.')

    def _matching_expenses(self, expenses):
        """Filter expenses falling within this budget's date range and optional category (BR6)."""
        budget_category = (self.category or '').strip().lower()
        matching = []
        for expense in expenses:
            if not (self.start_date <= expense.date <= self.end_date):
                continue
            if budget_category and (expense.category or '').strip().lower() != budget_category:
                continue
            matching.append(expense)
        return matching

    def calculate_spent(self, expenses):
        """Calculate total spent across matching expenses."""
        total = sum(
            (Decimal(expense.amount) for expense in self._matching_expenses(expenses)),
            Decimal('0.00'),
        )
        return total

    def calculate_remaining(self, expenses):
        """Calculate remaining budget (amount - spent); can be negative if exceeded (BR8)."""
        return Decimal(self.amount) - self.calculate_spent(expenses)

    def check_threshold(self, expenses):
        """Return True if spent >= amount * threshold/100 and spent <= amount."""
        spent = self.calculate_spent(expenses)
        threshold_amount = Decimal(self.amount) * (Decimal(str(self.threshold)) / Decimal('100'))
        return threshold_amount <= spent <= Decimal(self.amount)

    def check_exceeded(self, expenses):
        """Return True if spent > amount."""
        return self.calculate_spent(expenses) > Decimal(self.amount)

    def get_status(self, expenses):
        """Return Budget status per STD3: Normal, Threshold Reached, or Budget Exceeded."""
        if self.check_exceeded(expenses):
            return self.BudgetStatus.BUDGET_EXCEEDED.value
        if self.check_threshold(expenses):
            return self.BudgetStatus.THRESHOLD_REACHED.value
        return self.BudgetStatus.NORMAL.value

    def __str__(self):
        cat_label = self.category if self.category else 'All Categories'
        return f'Budget ({cat_label}): {self.amount} [{self.start_date} to {self.end_date}]'


class Expense(models.Model):
    """Financial expense record (BR7)."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='expenses')
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.01'))],
    )
    date = models.DateField()
    category = models.CharField(max_length=100)
    description = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date', '-created_at']

    def clean(self):
        super().clean()
        if self.amount is not None and self.amount <= 0:
            raise ValidationError('Expense amount must be greater than 0.')

    def __str__(self):
        return f'{self.category}: {self.amount} on {self.date}'


class Notification(models.Model):
    """In-app notifications for Event reminders (BR5, FR27) and Budget alerts (BR9, FR37)."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='notifications')
    event = models.ForeignKey(
        Event,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='notifications',
    )
    budget = models.ForeignKey(
        Budget,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='notifications',
    )
    notification_time = models.DateTimeField()
    message = models.CharField(max_length=300)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-notification_time']

    def __str__(self):
        return f'Notification ({self.user.email}): {self.message}'
