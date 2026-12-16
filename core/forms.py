from datetime import datetime

from django import forms
from django.conf import settings
from django.contrib.auth import authenticate
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from decimal import Decimal

from .models import Appointment, Budget, Event, Expense, Goal, Profile, Task, User
from .services import ConflictService, FinanceService, NotificationService


class RegistrationForm(forms.Form):
    """User registration form creating User and Profile with unique email and hashed password (FR1)."""

    full_name = forms.CharField(
        max_length=150,
        required=True,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Enter your full name'}),
    )
    email = forms.EmailField(
        required=True,
        widget=forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'name@example.com'}),
    )
    phone = forms.CharField(
        max_length=30,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Optional phone number'}),
    )
    password1 = forms.CharField(
        label='Password',
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Create a password'}),
    )
    password2 = forms.CharField(
        label='Confirm Password',
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Confirm your password'}),
    )

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('An account with this email address already exists.')
        return email

    def clean_password1(self):
        password = self.cleaned_data.get('password1')
        if password:
            validate_password(password)
        return password

    def clean(self):
        cleaned_data = super().clean()
        password1 = cleaned_data.get('password1')
        password2 = cleaned_data.get('password2')
        if password1 and password2 and password1 != password2:
            self.add_error('password2', 'Passwords do not match.')
        return cleaned_data

    @transaction.atomic
    def save(self):
        user = User.objects.create_user(
            email=self.cleaned_data['email'],
            password=self.cleaned_data['password1'],
        )
        Profile.objects.create(
            user=user,
            full_name=self.cleaned_data['full_name'].strip(),
            phone=(self.cleaned_data.get('phone') or '').strip(),
        )
        return user


class EmailLoginForm(forms.Form):
    """Email and password login form with generic error messaging (FR2, C1/NFR2)."""

    email = forms.EmailField(
        required=True,
        widget=forms.EmailInput(
            attrs={'class': 'form-control', 'placeholder': 'name@example.com', 'autofocus': True}
        ),
    )
    password = forms.CharField(
        required=True,
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Enter your password'}),
    )

    def __init__(self, request=None, *args, **kwargs):
        self.request = request
        self.user_cache = None
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned_data = super().clean()
        email = (cleaned_data.get('email') or '').strip().lower()
        password = cleaned_data.get('password')

        if email and password:
            self.user_cache = authenticate(self.request, username=email, password=password)
            if self.user_cache is None or not self.user_cache.is_active:
                raise forms.ValidationError('Invalid email or password.')
        return cleaned_data

    def get_user(self):
        return self.user_cache


class ProfileUpdateForm(forms.ModelForm):
    """Form to view and update user profile details (FR4, FR5)."""

    class Meta:
        model = Profile
        fields = ['full_name', 'phone']
        widgets = {
            'full_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Full name'}),
            'phone': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Phone number (optional)'}),
        }

    def save(self, commit=True):
        if commit:
            return self.instance.update_profile(
                full_name=self.cleaned_data.get('full_name', ''),
                phone=self.cleaned_data.get('phone', ''),
            )
        return super().save(commit=False)


class CustomPasswordChangeForm(PasswordChangeForm):
    """Password change form requiring current password with custom CSS styling (FR6)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-control'


# =============================================================================
# Appointment & Task Forms (FR7 - FR17, BR1, BR3)
# =============================================================================

class AppointmentForm(forms.Form):
    """
    Form for creating and editing Appointments (FR7, FR9, BR1).
    Collects title, date, start_time, and end_time on the same date, validating end_time > start_time.
    """

    title = forms.CharField(
        max_length=200,
        required=True,
        widget=forms.TextInput(
            attrs={'class': 'form-control', 'placeholder': 'e.g., Doctor Visit or Team Meeting'}
        ),
    )
    date = forms.DateField(
        required=True,
        widget=forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
    )
    start_time = forms.TimeField(
        required=True,
        widget=forms.TimeInput(attrs={'type': 'time', 'class': 'form-control'}),
    )
    end_time = forms.TimeField(
        required=True,
        widget=forms.TimeInput(attrs={'type': 'time', 'class': 'form-control'}),
    )

    def __init__(self, *args, instance=None, **kwargs):
        self.instance = instance
        initial = kwargs.setdefault('initial', {})
        if instance is not None:
            start_local = (
                timezone.localtime(instance.start_datetime)
                if timezone.is_aware(instance.start_datetime)
                else instance.start_datetime
            )
            end_local = (
                timezone.localtime(instance.end_datetime)
                if timezone.is_aware(instance.end_datetime)
                else instance.end_datetime
            )
            initial.setdefault('title', instance.title)
            initial.setdefault('date', start_local.date().strftime('%Y-%m-%d'))
            initial.setdefault('start_time', start_local.time().strftime('%H:%M'))
            initial.setdefault('end_time', end_local.time().strftime('%H:%M'))
        super().__init__(*args, **kwargs)

    def clean_title(self):
        title = (self.cleaned_data.get('title') or '').strip()
        if not title:
            raise forms.ValidationError('Appointment title is required.')
        return title

    def clean(self):
        cleaned_data = super().clean()
        appt_date = cleaned_data.get('date')
        start_time = cleaned_data.get('start_time')
        end_time = cleaned_data.get('end_time')

        if appt_date and start_time and end_time:
            start_dt = datetime.combine(appt_date, start_time)
            end_dt = datetime.combine(appt_date, end_time)
            if settings.USE_TZ:
                tz = timezone.get_current_timezone()
                start_dt = timezone.make_aware(start_dt, tz)
                end_dt = timezone.make_aware(end_dt, tz)

            try:
                ConflictService.validate_appointment_times(start_dt, end_dt)
            except ValidationError as exc:
                self.add_error('end_time', exc.messages[0])
                return cleaned_data

            cleaned_data['start_datetime'] = start_dt
            cleaned_data['end_datetime'] = end_dt

        return cleaned_data

    def save(self, user=None, commit=True):
        appointment = self.instance if self.instance is not None else Appointment()
        if user is not None:
            appointment.user = user
        appointment.title = self.cleaned_data['title']
        appointment.start_datetime = self.cleaned_data['start_datetime']
        appointment.end_datetime = self.cleaned_data['end_datetime']
        if commit:
            appointment.full_clean()
            appointment.save()
        return appointment


class TaskForm(forms.ModelForm):
    """
    Form for creating and editing Tasks (FR12, FR14, BR3).
    Requires title, due date & time, priority (Low/Medium/High), and status (default: To Do).
    """

    due_datetime = forms.DateTimeField(
        label='Due Date & Time',
        required=True,
        input_formats=['%Y-%m-%dT%H:%M', '%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M'],
        widget=forms.DateTimeInput(
            format='%Y-%m-%dT%H:%M',
            attrs={'type': 'datetime-local', 'class': 'form-control'},
        ),
    )

    class Meta:
        model = Task
        fields = ['title', 'due_datetime', 'priority', 'status']
        widgets = {
            'title': forms.TextInput(
                attrs={'class': 'form-control', 'placeholder': 'e.g., Submit Software Engineering Report'}
            ),
            'priority': forms.Select(attrs={'class': 'form-control'}),
            'status': forms.Select(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk and self.instance.due_datetime:
            due_local = (
                timezone.localtime(self.instance.due_datetime)
                if timezone.is_aware(self.instance.due_datetime)
                else self.instance.due_datetime
            )
            self.initial['due_datetime'] = due_local.strftime('%Y-%m-%dT%H:%M')
        elif not self.instance.pk:
            self.fields['status'].initial = Task.TaskStatus.TO_DO

    def clean_title(self):
        title = (self.cleaned_data.get('title') or '').strip()
        if not title:
            raise forms.ValidationError('Task title is required.')
        return title

    def clean(self):
        cleaned_data = super().clean()
        title = cleaned_data.get('title')
        due_datetime = cleaned_data.get('due_datetime')
        priority = cleaned_data.get('priority')
        status = cleaned_data.get('status')

        if title and due_datetime and priority and status:
            try:
                ConflictService.validate_task_data(title, due_datetime, priority, status)
            except ValidationError as exc:
                raise forms.ValidationError(exc.messages)

        return cleaned_data

    def save(self, user=None, commit=True):
        task = super().save(commit=False)
        if user is not None:
            task.user = user
        if commit:
            task.full_clean()
            task.save()
        return task


class TaskStatusForm(forms.Form):
    """Quick status update form for tasks (FR15, STD1)."""

    status = forms.ChoiceField(choices=Task.TaskStatus.choices)


# =============================================================================
# Goal & Event Forms (FR18 - FR27, BR4, BR5)
# =============================================================================

class GoalForm(forms.ModelForm):
    """
    Form for creating and editing Goals (FR18, FR20, BR4).
    New goals only ask for a title and always start at 0% progress / Active status (BR4).
    Editing a goal allows updating both title and progress (0-100%), automatically
    transitioning status between Active and Completed (STD2).
    """

    progress = forms.FloatField(
        label='Progress (%)',
        min_value=0.0,
        max_value=100.0,
        required=True,
        widget=forms.NumberInput(
            attrs={
                'class': 'form-control',
                'min': '0',
                'max': '100',
                'step': '1',
                'placeholder': '0 to 100',
            }
        ),
    )

    class Meta:
        model = Goal
        fields = ['title', 'progress']
        widgets = {
            'title': forms.TextInput(
                attrs={'class': 'form-control', 'placeholder': 'e.g., Read 12 Books This Year'}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not (self.instance and self.instance.pk):
            self.fields.pop('progress', None)

    def clean_title(self):
        title = (self.cleaned_data.get('title') or '').strip()
        if not title:
            raise forms.ValidationError('Goal title is required.')
        return title

    def save(self, user=None, commit=True):
        is_new = not (self.instance and self.instance.pk)
        goal = super().save(commit=False)
        if user is not None:
            goal.user = user

        if is_new:
            goal.progress = 0.0
            goal.status = Goal.GoalStatus.ACTIVE
            if commit:
                goal.full_clean()
                goal.save()
            return goal

        if commit:
            goal.title = self.cleaned_data['title']
            goal.save(update_fields=['title'])
            goal.update_progress(self.cleaned_data['progress'])
        return goal


class GoalProgressForm(forms.Form):
    """Quick inline progress update form for goals (FR21, BR4, STD2)."""

    progress = forms.FloatField(
        min_value=0.0,
        max_value=100.0,
        required=True,
        error_messages={
            'min_value': 'Progress must be between 0 and 100.',
            'max_value': 'Progress must be between 0 and 100.',
            'invalid': 'Enter a valid number between 0 and 100.',
        },
    )


class EventForm(forms.ModelForm):
    """
    Form for creating and editing Events with optional preset and custom reminder
    notifications (FR23, FR25, FR27, BR5).
    """

    DATETIME_INPUT_FORMATS = ['%Y-%m-%dT%H:%M', '%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M']

    event_datetime = forms.DateTimeField(
        label='Event Date & Time',
        required=True,
        input_formats=DATETIME_INPUT_FORMATS,
        widget=forms.DateTimeInput(
            format='%Y-%m-%dT%H:%M',
            attrs={'type': 'datetime-local', 'class': 'form-control'},
        ),
    )
    reminder_15_min = forms.BooleanField(
        label='15 minutes before event',
        required=False,
    )
    reminder_1_hour = forms.BooleanField(
        label='1 hour before event',
        required=False,
    )
    reminder_1_day = forms.BooleanField(
        label='1 day before event',
        required=False,
    )

    class Meta:
        model = Event
        fields = ['title', 'event_datetime']
        widgets = {
            'title': forms.TextInput(
                attrs={'class': 'form-control', 'placeholder': 'e.g., Project Presentation or Birthday Dinner'}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.custom_reminder_values = []
        if self.instance and self.instance.pk and self.instance.event_datetime:
            event_local = (
                timezone.localtime(self.instance.event_datetime)
                if timezone.is_aware(self.instance.event_datetime)
                else self.instance.event_datetime
            )
            self.initial['event_datetime'] = event_local.strftime('%Y-%m-%dT%H:%M')

    def clean_title(self):
        title = (self.cleaned_data.get('title') or '').strip()
        if not title:
            raise forms.ValidationError('Event title is required.')
        return title

    def _extract_raw_custom_reminders(self):
        if not self.is_bound:
            return []
        if hasattr(self.data, 'getlist'):
            raw_list = self.data.getlist('custom_reminders')
        else:
            raw_val = self.data.get('custom_reminders', [])
            if isinstance(raw_val, (list, tuple)):
                raw_list = list(raw_val)
            elif raw_val:
                raw_list = [raw_val]
            else:
                raw_list = []
        return [str(val).strip() for val in raw_list if str(val).strip()]

    def clean(self):
        cleaned_data = super().clean()
        raw_custom = self._extract_raw_custom_reminders()
        self.custom_reminder_values = raw_custom

        parser = forms.DateTimeField(input_formats=self.DATETIME_INPUT_FORMATS)
        parsed_custom = []
        for raw_dt in raw_custom:
            try:
                dt = parser.clean(raw_dt)
            except forms.ValidationError:
                self.add_error(
                    None,
                    f'Invalid custom reminder date/time: "{raw_dt}". Please select a valid date and time.',
                )
                continue
            if settings.USE_TZ and timezone.is_naive(dt):
                dt = timezone.make_aware(dt, timezone.get_current_timezone())
            parsed_custom.append(dt)

        cleaned_data['parsed_custom_reminders'] = parsed_custom
        return cleaned_data

    def get_requested_reminder_times(self):
        """Return list of all reminder datetimes selected via presets or custom inputs."""
        event_dt = self.cleaned_data.get('event_datetime')
        reminder_times = []

        if event_dt is not None:
            preset_map = (
                ('reminder_15_min', '15_min'),
                ('reminder_1_hour', '1_hour'),
                ('reminder_1_day', '1_day'),
            )
            for field_name, preset_key in preset_map:
                if self.cleaned_data.get(field_name):
                    reminder_times.append(
                        NotificationService.calculate_preset_reminder_time(event_dt, preset_key)
                    )

        reminder_times.extend(self.cleaned_data.get('parsed_custom_reminders', []))
        return reminder_times

    def save(self, user=None, commit=True):
        event = super().save(commit=False)
        if user is not None:
            event.user = user
        if commit:
            event.full_clean()
            event.save()
        return event


# =============================================================================
# Finance Forms: Budgets, Expenses & Status Filter (FR28 - FR37, BR6, BR7)
# =============================================================================

class BudgetForm(forms.ModelForm):
    """
    Form for creating and editing Budgets (FR28, FR30, BR6).
    Validates amount > 0, end_date >= start_date, threshold 0-100%, and optional category.
    """

    class Meta:
        model = Budget
        fields = ['amount', 'start_date', 'end_date', 'category', 'threshold']
        labels = {
            'amount': 'Budget Amount',
            'start_date': 'Start Date',
            'end_date': 'End Date',
            'category': 'Category (Optional)',
            'threshold': 'Alert Threshold (%)',
        }
        widgets = {
            'amount': forms.NumberInput(
                attrs={
                    'class': 'form-control',
                    'step': '0.01',
                    'min': '0.01',
                    'placeholder': 'e.g., 500.00',
                }
            ),
            'start_date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'end_date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'category': forms.TextInput(
                attrs={
                    'class': 'form-control',
                    'placeholder': 'Leave blank for all expenses in period (e.g., Food)',
                    'list': 'finance-categories-list',
                }
            ),
            'threshold': forms.NumberInput(
                attrs={
                    'class': 'form-control',
                    'step': '1',
                    'min': '0',
                    'max': '100',
                    'placeholder': 'e.g., 80',
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            if self.instance.start_date:
                self.initial['start_date'] = self.instance.start_date.strftime('%Y-%m-%d')
            if self.instance.end_date:
                self.initial['end_date'] = self.instance.end_date.strftime('%Y-%m-%d')

    def clean_category(self):
        return (self.cleaned_data.get('category') or '').strip()

    def clean(self):
        cleaned_data = super().clean()
        amount = cleaned_data.get('amount')
        start_date = cleaned_data.get('start_date')
        end_date = cleaned_data.get('end_date')
        threshold = cleaned_data.get('threshold')

        if amount is not None and amount <= Decimal('0'):
            self.add_error('amount', 'Budget amount must be greater than 0.')
        if start_date and end_date and end_date < start_date:
            self.add_error('end_date', 'End date must be on or after start date.')
        if threshold is not None and (threshold < 0 or threshold > 100):
            self.add_error('threshold', 'Threshold must be between 0 and 100.')

        if not self.errors and amount is not None and start_date and end_date and threshold is not None:
            try:
                FinanceService.validate_budget_data(amount, start_date, end_date, threshold)
            except ValidationError as exc:
                raise forms.ValidationError(exc.messages)

        return cleaned_data

    def save(self, user=None, commit=True):
        budget = super().save(commit=False)
        if user is not None:
            budget.user = user
        if commit:
            budget.full_clean()
            budget.save()
        return budget


class ExpenseForm(forms.ModelForm):
    """
    Form for creating and editing Expenses (FR32, FR34, BR7).
    Validates amount > 0, date, required category, and optional description.
    """

    class Meta:
        model = Expense
        fields = ['amount', 'date', 'category', 'description']
        labels = {
            'amount': 'Amount',
            'date': 'Date',
            'category': 'Category',
            'description': 'Description (Optional)',
        }
        widgets = {
            'amount': forms.NumberInput(
                attrs={
                    'class': 'form-control',
                    'step': '0.01',
                    'min': '0.01',
                    'placeholder': 'e.g., 45.50',
                }
            ),
            'date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'category': forms.TextInput(
                attrs={
                    'class': 'form-control',
                    'placeholder': 'e.g., Food, Transport, Utilities',
                    'list': 'finance-categories-list',
                }
            ),
            'description': forms.Textarea(
                attrs={
                    'class': 'form-control',
                    'rows': 3,
                    'placeholder': 'Optional notes about this expense',
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk and self.instance.date:
            self.initial['date'] = self.instance.date.strftime('%Y-%m-%d')
        elif not self.instance.pk:
            self.fields['date'].initial = timezone.localdate().strftime('%Y-%m-%d')

    def clean_category(self):
        category = (self.cleaned_data.get('category') or '').strip()
        if not category:
            raise forms.ValidationError('Expense category is required.')
        return category

    def clean_description(self):
        return (self.cleaned_data.get('description') or '').strip()

    def clean(self):
        cleaned_data = super().clean()
        amount = cleaned_data.get('amount')
        expense_date = cleaned_data.get('date')
        category = cleaned_data.get('category')

        if amount is not None and amount <= Decimal('0'):
            self.add_error('amount', 'Expense amount must be greater than 0.')

        if not self.errors and amount is not None and expense_date and category:
            try:
                FinanceService.validate_expense_data(amount, expense_date, category)
            except ValidationError as exc:
                raise forms.ValidationError(exc.messages)

        return cleaned_data

    def save(self, user=None, commit=True):
        expense = super().save(commit=False)
        if user is not None:
            expense.user = user
        if commit:
            expense.full_clean()
            expense.save()
        return expense


class FinancialStatusFilterForm(forms.Form):
    """Filter form for Review Financial Status view (UC15, FR36)."""

    budget = forms.ModelChoiceField(
        queryset=Budget.objects.none(),
        required=False,
        empty_label='All Matching Budgets',
        widget=forms.Select(attrs={'class': 'form-control'}),
    )
    start_date = forms.DateField(
        required=False,
        label='Period Start Date',
        widget=forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
    )
    end_date = forms.DateField(
        required=False,
        label='Period End Date',
        widget=forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
    )
    category = forms.CharField(
        required=False,
        max_length=100,
        label='Category',
        widget=forms.TextInput(
            attrs={
                'class': 'form-control',
                'placeholder': 'Any category',
                'list': 'finance-categories-list',
            }
        ),
    )

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if user is not None and user.is_authenticated:
            self.fields['budget'].queryset = Budget.objects.filter(user=user).order_by('-start_date', '-created_at')

    def clean_category(self):
        return (self.cleaned_data.get('category') or '').strip()

    def clean(self):
        cleaned_data = super().clean()
        start_date = cleaned_data.get('start_date')
        end_date = cleaned_data.get('end_date')
        if start_date and end_date and end_date < start_date:
            self.add_error('end_date', 'End date must be on or after start date.')
        return cleaned_data


# =============================================================================
# Summary Filter Forms (FR39, FR40)
# =============================================================================

class GoalSummaryFilterForm(forms.Form):
    """Filter form for Goal Progress Summary (FR39, UC17)."""

    STATUS_CHOICES = [
        ('', 'All Statuses'),
        (Goal.GoalStatus.ACTIVE, 'Active'),
        (Goal.GoalStatus.COMPLETED, 'Completed'),
    ]

    min_progress = forms.FloatField(
        required=False,
        min_value=0.0,
        max_value=100.0,
        label='Minimum Progress (%)',
        error_messages={
            'min_value': 'Minimum progress must be between 0 and 100.',
            'max_value': 'Minimum progress must be between 0 and 100.',
            'invalid': 'Enter a valid percentage between 0 and 100.',
        },
        widget=forms.NumberInput(
            attrs={
                'class': 'form-control',
                'min': '0',
                'max': '100',
                'step': '1',
                'placeholder': 'e.g., 50',
            }
        ),
    )
    status = forms.ChoiceField(
        required=False,
        choices=STATUS_CHOICES,
        label='Status',
        widget=forms.Select(attrs={'class': 'form-control'}),
    )


class FinancialSummaryFilterForm(forms.Form):
    """Filter form for Financial Activity Summary (FR40, UC18)."""

    start_date = forms.DateField(
        required=False,
        label='Start Date',
        widget=forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
    )
    end_date = forms.DateField(
        required=False,
        label='End Date',
        widget=forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
    )
    category = forms.CharField(
        required=False,
        max_length=100,
        label='Expense Category',
        widget=forms.TextInput(
            attrs={
                'class': 'form-control',
                'placeholder': 'All categories (e.g., Food)',
                'list': 'finance-categories-list',
            }
        ),
    )

    def clean_category(self):
        return (self.cleaned_data.get('category') or '').strip()

    def clean(self):
        cleaned_data = super().clean()
        start_date = cleaned_data.get('start_date')
        end_date = cleaned_data.get('end_date')
        if start_date and end_date and end_date < start_date:
            self.add_error('end_date', 'End date must be on or after start date.')
        return cleaned_data
