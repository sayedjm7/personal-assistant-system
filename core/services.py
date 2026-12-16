from datetime import timedelta
from decimal import Decimal, InvalidOperation
import math

from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils import timezone

from .models import Appointment, Budget, Event, Expense, Goal, Notification, Task


class ConflictService:
    """
    SOLID Single Responsibility Service for scheduling validation and conflict detection.
    Implements BR1, BR2, BR3, and BR10.
    """

    @staticmethod
    def validate_appointment_times(start_datetime, end_datetime):
        """
        BR1: Appointment requires start_datetime and end_datetime;
        end_datetime must be after start_datetime and on the same date.
        """
        if start_datetime is None or end_datetime is None:
            raise ValidationError('Both start time and end time are required.')

        start_local = (
            timezone.localtime(start_datetime)
            if timezone.is_aware(start_datetime)
            else start_datetime
        )
        end_local = (
            timezone.localtime(end_datetime)
            if timezone.is_aware(end_datetime)
            else end_datetime
        )

        if end_datetime <= start_datetime:
            raise ValidationError('End time must be after start time.')

        if start_local.date() != end_local.date():
            raise ValidationError('Appointment start and end must be on the same date.')

    @staticmethod
    def validate_task_data(title, due_datetime, priority, status=Task.TaskStatus.TO_DO):
        """
        BR3: Task requires title, due date & time, valid priority (Low, Medium, High),
        and valid status (To Do, In Progress, Done).
        """
        if not (title or '').strip():
            raise ValidationError('Task title is required.')

        if due_datetime is None:
            raise ValidationError('Task due date and time are required.')

        if priority not in Task.Priority.values:
            raise ValidationError(f'Invalid priority: {priority}.')

        if status not in Task.TaskStatus.values:
            raise ValidationError(f'Invalid status: {status}.')

    @staticmethod
    def check_appointment_conflicts(user, start_datetime, end_datetime, exclude_pk=None):
        """
        BR2: Return list of the user's appointments overlapping with
        [start_datetime, end_datetime] (start1 < end2 and start2 < end1).
        Ignores exclude_pk when editing an existing appointment.
        """
        if start_datetime is None or end_datetime is None:
            return []

        user_appointments = Appointment.objects.filter(user=user).order_by('start_datetime')
        candidate = Appointment(
            pk=exclude_pk,
            user=user,
            title='',
            start_datetime=start_datetime,
            end_datetime=end_datetime,
        )
        return candidate.check_conflict(user_appointments)

    @staticmethod
    def check_task_conflicts(user, due_datetime):
        """
        BR10: Return list of the user's appointments conflicting with a task's due_datetime
        (appointment.start_datetime <= task.due_datetime <= appointment.end_datetime).
        """
        if due_datetime is None:
            return []

        user_appointments = Appointment.objects.filter(user=user).order_by('start_datetime')
        candidate = Task(
            user=user,
            title='',
            due_datetime=due_datetime,
        )
        return candidate.check_conflict(user_appointments)


class NotificationService:
    """
    SOLID Single Responsibility Service for managing in-app notifications
    and event reminders (FR27, BR5).
    """

    PRESET_OFFSETS = {
        '15_min': timedelta(minutes=15),
        '1_hour': timedelta(hours=1),
        '1_day': timedelta(days=1),
    }

    @staticmethod
    def get_due_notifications(user, now=None):
        """
        Return unread notifications for the user whose notification_time <= current time (BR5).
        """
        if user is None or not user.is_authenticated:
            return Notification.objects.none()

        current_time = now if now is not None else timezone.now()
        return (
            Notification.objects.filter(
                user=user,
                is_read=False,
                notification_time__lte=current_time,
            )
            .select_related('event', 'budget')
            .order_by('-notification_time')
        )

    @classmethod
    def calculate_preset_reminder_time(cls, event_datetime, preset_key):
        """Compute reminder datetime from an event datetime and a preset offset key."""
        if event_datetime is None:
            raise ValidationError('Event date and time is required to schedule a reminder.')
        offset = cls.PRESET_OFFSETS.get(preset_key)
        if offset is None:
            raise ValidationError(f'Unsupported reminder preset: {preset_key}.')
        return event_datetime - offset

    @staticmethod
    def build_event_reminder_message(event):
        """Format a clear human-readable reminder message for an event."""
        event_local = (
            timezone.localtime(event.event_datetime)
            if timezone.is_aware(event.event_datetime)
            else event.event_datetime
        )
        return f'Event Reminder: "{event.title}" is scheduled for {event_local.strftime("%Y-%m-%d %H:%M")}.'

    @classmethod
    def create_event_reminder(cls, user, event, notification_time, message=None):
        """
        Create an in-app reminder notification for an event owned by the user (FR27, BR5).
        Avoids creating duplicate reminders with the exact same event and notification_time.
        """
        if notification_time is None:
            raise ValidationError('Reminder date and time is required.')
        if event.user_id != user.id:
            raise ValidationError('Cannot create a reminder for an event owned by another user.')

        existing = Notification.objects.filter(
            user=user,
            event=event,
            notification_time=notification_time,
        ).first()
        if existing is not None:
            return existing

        reminder_message = (message or '').strip() or cls.build_event_reminder_message(event)
        return Notification.objects.create(
            user=user,
            event=event,
            notification_time=notification_time,
            message=reminder_message,
        )

    @classmethod
    def add_event_reminders(cls, user, event, reminder_times):
        """Create multiple reminder notifications for an event from a list of datetimes."""
        created = []
        for reminder_time in reminder_times:
            if reminder_time is not None:
                notification = cls.create_event_reminder(
                    user=user,
                    event=event,
                    notification_time=reminder_time,
                )
                created.append(notification)
        return created

    @staticmethod
    def remove_event_reminder(user, event, notification_pk):
        """Delete a specific reminder notification belonging to the user's event."""
        deleted_count, _ = Notification.objects.filter(
            pk=notification_pk,
            user=user,
            event=event,
        ).delete()
        return deleted_count > 0

    @staticmethod
    def dismiss_notification(user, notification_pk):
        """Mark a single notification owned by the user as read (dismissed)."""
        updated = Notification.objects.filter(
            pk=notification_pk,
            user=user,
            is_read=False,
        ).update(is_read=True)
        return updated > 0

    @staticmethod
    def dismiss_all_due_notifications(user, now=None):
        """Mark all currently due unread notifications for the user as read."""
        current_time = now if now is not None else timezone.now()
        return Notification.objects.filter(
            user=user,
            is_read=False,
            notification_time__lte=current_time,
        ).update(is_read=True)


class FinanceService:
    """
    SOLID Single Responsibility Service for personal finance calculations,
    budget status evaluation, and threshold/exceeded alerting.
    Implements BR6, BR7, BR8, BR9, and UC15 (FR28 - FR37).
    """

    TWO_PLACES = Decimal('0.01')

    @staticmethod
    def validate_budget_data(amount, start_date, end_date, threshold):
        """
        BR6: Budget requires amount > 0, start_date, end_date >= start_date,
        and threshold between 0 and 100 (%).
        """
        if amount is None:
            raise ValidationError('Budget amount is required.')
        try:
            amount_dec = Decimal(str(amount))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValidationError('Budget amount must be a valid number.') from exc
        if not amount_dec.is_finite() or amount_dec <= 0:
            raise ValidationError('Budget amount must be greater than 0.')

        if start_date is None or end_date is None:
            raise ValidationError('Both start date and end date are required.')
        if end_date < start_date:
            raise ValidationError('End date must be on or after start date.')

        if threshold is None:
            raise ValidationError('Alert threshold percentage is required.')
        try:
            threshold_val = float(threshold)
        except (TypeError, ValueError) as exc:
            raise ValidationError('Threshold must be a number between 0 and 100.') from exc
        if not math.isfinite(threshold_val) or threshold_val < 0 or threshold_val > 100:
            raise ValidationError('Threshold must be between 0 and 100.')

    @staticmethod
    def validate_expense_data(amount, date, category):
        """
        BR7: Expense requires amount > 0, date, and non-empty category.
        """
        if amount is None:
            raise ValidationError('Expense amount is required.')
        try:
            amount_dec = Decimal(str(amount))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValidationError('Expense amount must be a valid number.') from exc
        if not amount_dec.is_finite() or amount_dec <= 0:
            raise ValidationError('Expense amount must be greater than 0.')

        if date is None:
            raise ValidationError('Expense date is required.')

        if not (category or '').strip():
            raise ValidationError('Expense category is required.')

    @staticmethod
    def get_matching_expenses(user, budget):
        """
        BR6: Return user's expenses falling within the budget's date range
        and matching its category (or all expenses in the period if category is blank).
        """
        qs = Expense.objects.filter(
            user=user,
            date__gte=budget.start_date,
            date__lte=budget.end_date,
        )
        budget_category = (budget.category or '').strip()
        if budget_category:
            qs = qs.filter(category__iexact=budget_category)
        return qs.order_by('-date', '-created_at')

    @classmethod
    def calculate_budget_status(cls, budget, expenses=None):
        """
        UC15 / BR8 / STD3: Calculate total spent, remaining budget (negative if exceeded),
        percentage spent, and status ('Normal', 'Threshold Reached', or 'Budget Exceeded')
        for a single Budget.
        """
        if expenses is None:
            matching_expenses = list(cls.get_matching_expenses(budget.user, budget))
        else:
            matching_expenses = budget._matching_expenses(expenses)

        spent = budget.calculate_spent(matching_expenses).quantize(cls.TWO_PLACES)
        remaining = budget.calculate_remaining(matching_expenses).quantize(cls.TWO_PLACES)
        threshold_amount = (
            Decimal(budget.amount) * (Decimal(str(budget.threshold)) / Decimal('100'))
        ).quantize(cls.TWO_PLACES)
        status = budget.get_status(matching_expenses)
        is_exceeded = budget.check_exceeded(matching_expenses)
        is_threshold_reached = budget.check_threshold(matching_expenses)

        if budget.amount and budget.amount > 0:
            percent_used = float((spent / Decimal(budget.amount)) * Decimal('100'))
        else:
            percent_used = 0.0

        progress_width = min(max(percent_used, 0.0), 100.0)

        return {
            'budget': budget,
            'category_label': budget.category.strip() if budget.category and budget.category.strip() else 'All Categories',
            'spent': spent,
            'remaining': remaining,
            'threshold_amount': threshold_amount,
            'percent_used': round(percent_used, 1),
            'progress_width': round(progress_width, 1),
            'status': status,
            'is_threshold_reached': is_threshold_reached,
            'is_exceeded': is_exceeded,
            'matching_expenses': matching_expenses,
            'expense_count': len(matching_expenses),
        }

    @classmethod
    def review_financial_status(cls, user, budget=None, start_date=None, end_date=None, category=None):
        """
        UC15: Review financial status for a specific budget, or for all user budgets
        matching optional period (start_date, end_date) and category filters.
        Returns a list of budget status dictionaries.
        """
        if budget is not None:
            if budget.user_id != user.id:
                raise ValidationError('Cannot review a budget owned by another user.')
            budgets = [budget]
        else:
            qs = Budget.objects.filter(user=user).order_by('-start_date', '-created_at')
            if start_date is not None:
                qs = qs.filter(end_date__gte=start_date)
            if end_date is not None:
                qs = qs.filter(start_date__lte=end_date)
            clean_category = (category or '').strip()
            if clean_category:
                qs = qs.filter(Q(category__iexact=clean_category) | Q(category=''))
            budgets = list(qs)

        user_expenses = list(Expense.objects.filter(user=user).order_by('-date', '-created_at'))
        return [cls.calculate_budget_status(b, expenses=user_expenses) for b in budgets]

    @staticmethod
    def _budget_matches_expense_info(budget, expense_date, expense_category):
        """Return True if an expense (date, category) falls under the given budget (BR6)."""
        if expense_date is None:
            return False
        if not (budget.start_date <= expense_date <= budget.end_date):
            return False
        budget_cat = (budget.category or '').strip().lower()
        if budget_cat and (expense_category or '').strip().lower() != budget_cat:
            return False
        return True

    @staticmethod
    def build_budget_alert_message(status_info):
        """Format a clear human-readable budget alert message (BR9, FR37)."""
        budget = status_info['budget']
        cat_label = status_info['category_label']
        period_str = f'{budget.start_date} to {budget.end_date}'
        spent = status_info['spent']
        amount = budget.amount
        remaining = status_info['remaining']

        if status_info['status'] == Budget.BudgetStatus.BUDGET_EXCEEDED.value:
            return (
                f'Budget Exceeded for "{cat_label}" ({period_str}): '
                f'Spent {spent:.2f} of {amount:.2f} (Remaining: {remaining:.2f}).'
            )
        if status_info['status'] == Budget.BudgetStatus.THRESHOLD_REACHED.value:
            return (
                f'Budget Threshold Reached ({budget.threshold:.0f}%) for "{cat_label}" ({period_str}): '
                f'Spent {spent:.2f} of {amount:.2f} (Remaining: {remaining:.2f}).'
            )
        return ''

    @classmethod
    def sync_budget_notification(cls, user, status_info):
        """
        Create or update an in-app Notification when a budget is at Threshold Reached
        or Budget Exceeded, and clear stale unread alerts if status returns to Normal (BR9, FR37).
        Returns an alert dict if an active warning/exceeded condition exists, otherwise None.
        """
        budget = status_info['budget']
        status = status_info['status']

        if status == Budget.BudgetStatus.NORMAL.value:
            Notification.objects.filter(
                user=user,
                budget=budget,
                is_read=False,
            ).update(is_read=True)
            return None

        message = cls.build_budget_alert_message(status_info)
        now = timezone.now()

        # Keep a single up-to-date unread alert per budget so figures stay accurate
        existing_unread = Notification.objects.filter(
            user=user,
            budget=budget,
            is_read=False,
        ).order_by('-notification_time')

        if existing_unread.exists():
            primary = existing_unread.first()
            existing_unread.exclude(pk=primary.pk).update(is_read=True)
            primary.message = message
            primary.notification_time = now
            primary.save(update_fields=['message', 'notification_time'])
        else:
            Notification.objects.create(
                user=user,
                budget=budget,
                notification_time=now,
                message=message,
                is_read=False,
            )

        level = 'error' if status == Budget.BudgetStatus.BUDGET_EXCEEDED.value else 'warning'
        return {
            'level': level,
            'status': status,
            'budget': budget,
            'message': message,
        }

    @classmethod
    def evaluate_expense_change(cls, user, affected_expense_pairs):
        """
        BR9 (UC15): Recalculate all user budgets affected by an expense creation,
        update, or deletion, sync in-app budget Notifications, and return active alerts.

        affected_expense_pairs: iterable of (expense_date, expense_category) tuples
        representing the old and/or new expense values.
        """
        pairs = [pair for pair in affected_expense_pairs if pair and pair[0] is not None]
        if not pairs:
            return []

        user_budgets = list(Budget.objects.filter(user=user).order_by('-start_date'))
        affected_budgets = [
            budget
            for budget in user_budgets
            if any(cls._budget_matches_expense_info(budget, d, c) for d, c in pairs)
        ]
        if not affected_budgets:
            return []

        user_expenses = list(Expense.objects.filter(user=user))
        alerts = []
        for budget in affected_budgets:
            status_info = cls.calculate_budget_status(budget, expenses=user_expenses)
            alert = cls.sync_budget_notification(user, status_info)
            if alert is not None:
                alerts.append(alert)
        return alerts

    @classmethod
    def evaluate_budget_change(cls, user, budget):
        """
        Recalculate a newly created or updated budget against existing expenses
        and sync its in-app alert notification if threshold/exceeded is already met.
        """
        status_info = cls.calculate_budget_status(budget)
        alert = cls.sync_budget_notification(user, status_info)
        return status_info, alert

    @staticmethod
    def get_user_categories(user):
        """Return a sorted list of distinct non-empty categories from user's budgets and expenses."""
        expense_cats = Expense.objects.filter(user=user).values_list('category', flat=True)
        budget_cats = Budget.objects.filter(user=user).values_list('category', flat=True)
        seen = {}
        for raw in list(expense_cats) + list(budget_cats):
            cleaned = (raw or '').strip()
            if cleaned and cleaned.lower() not in seen:
                seen[cleaned.lower()] = cleaned
        return sorted(seen.values(), key=str.lower)


class DashboardService:
    """
    SOLID Single Responsibility Service for assembling Dashboard overview data (FR38, BR11),
    Goal Progress Summary (FR39), and Financial Activity Summary (FR40).
    """

    UPCOMING_WINDOW_DAYS = 7
    TWO_PLACES = Decimal('0.01')

    @classmethod
    def get_dashboard_data(cls, user, now=None):
        """
        FR38 / BR11: Collect dashboard overview strictly for the authenticated user:
        - Upcoming appointments in the next 7 days
        - Upcoming events in the next 7 days
        - Pending tasks (To Do and In Progress only)
        - Active goals (Active status only)
        - Current budget status cards (budgets active on today's date)
        - Due unread in-app notifications (notification_time <= now)
        """
        current_time = now if now is not None else timezone.now()
        window_end = current_time + timedelta(days=cls.UPCOMING_WINDOW_DAYS)
        today = (
            timezone.localdate(current_time)
            if timezone.is_aware(current_time)
            else current_time.date()
        )

        upcoming_appointments = list(
            Appointment.objects.filter(
                user=user,
                start_datetime__gte=current_time,
                start_datetime__lte=window_end,
            ).order_by('start_datetime')
        )

        upcoming_events = list(
            Event.objects.filter(
                user=user,
                event_datetime__gte=current_time,
                event_datetime__lte=window_end,
            )
            .prefetch_related('notifications')
            .order_by('event_datetime')
        )

        pending_tasks = list(
            Task.objects.filter(
                user=user,
                status__in=[Task.TaskStatus.TO_DO, Task.TaskStatus.IN_PROGRESS],
            ).order_by('due_datetime')
        )

        active_goals = list(
            Goal.objects.filter(
                user=user,
                status=Goal.GoalStatus.ACTIVE,
            ).order_by('-progress', '-created_at')
        )

        current_budgets = list(
            Budget.objects.filter(
                user=user,
                start_date__lte=today,
                end_date__gte=today,
            ).order_by('end_date', '-start_date')
        )
        user_expenses = list(Expense.objects.filter(user=user))
        current_budget_statuses = [
            FinanceService.calculate_budget_status(budget, expenses=user_expenses)
            for budget in current_budgets
        ]

        due_notifications = list(
            NotificationService.get_due_notifications(user, now=current_time)
        )

        return {
            'window_start': current_time,
            'window_end': window_end,
            'today': today,
            'upcoming_appointments': upcoming_appointments,
            'upcoming_events': upcoming_events,
            'pending_tasks': pending_tasks,
            'active_goals': active_goals,
            'current_budget_statuses': current_budget_statuses,
            'due_notifications': due_notifications,
            'counts': {
                'upcoming_appointments': len(upcoming_appointments),
                'upcoming_events': len(upcoming_events),
                'pending_tasks': len(pending_tasks),
                'active_goals': len(active_goals),
                'current_budgets': len(current_budget_statuses),
                'due_notifications': len(due_notifications),
            },
        }

    @staticmethod
    def get_goal_progress_summary(user, min_progress=None, status=None):
        """
        FR39 (UC17): Return user's goals filtered by optional minimum progress percentage
        (0-100) and optional status, along with summary statistics.
        """
        base_qs = Goal.objects.filter(user=user)
        overall_count = base_qs.count()

        qs = base_qs
        if min_progress is not None:
            qs = qs.filter(progress__gte=float(min_progress))
        clean_status = (status or '').strip()
        if clean_status in Goal.GoalStatus.values:
            qs = qs.filter(status=clean_status)

        goals = list(qs.order_by('-progress', '-created_at'))
        total_count = len(goals)
        active_count = sum(1 for g in goals if g.status == Goal.GoalStatus.ACTIVE)
        completed_count = sum(1 for g in goals if g.status == Goal.GoalStatus.COMPLETED)
        average_progress = (
            round(sum(g.progress for g in goals) / total_count, 1)
            if total_count > 0
            else 0.0
        )

        return {
            'goals': goals,
            'overall_count': overall_count,
            'total_count': total_count,
            'active_count': active_count,
            'completed_count': completed_count,
            'average_progress': average_progress,
        }

    @classmethod
    def get_financial_activity_summary(cls, user, start_date=None, end_date=None, category=None):
        """
        FR40 (UC18): Return user's expenses filtered by optional date range (start_date, end_date)
        and expense category, with accurate totals, category breakdown, and matching budgets.
        """
        qs = Expense.objects.filter(user=user)
        if start_date is not None:
            qs = qs.filter(date__gte=start_date)
        if end_date is not None:
            qs = qs.filter(date__lte=end_date)
        clean_category = (category or '').strip()
        if clean_category:
            qs = qs.filter(category__iexact=clean_category)

        expenses = list(qs.order_by('-date', '-created_at'))
        total_amount = sum(
            (Decimal(expense.amount) for expense in expenses),
            Decimal('0.00'),
        ).quantize(cls.TWO_PLACES)
        expense_count = len(expenses)
        average_expense = (
            (total_amount / Decimal(expense_count)).quantize(cls.TWO_PLACES)
            if expense_count > 0
            else Decimal('0.00')
        )

        # Aggregate totals by category (case-insensitive grouping, preserving display label)
        grouped = {}
        for expense in expenses:
            raw_cat = (expense.category or 'Uncategorized').strip() or 'Uncategorized'
            key = raw_cat.lower()
            if key not in grouped:
                grouped[key] = {
                    'category': raw_cat,
                    'count': 0,
                    'total': Decimal('0.00'),
                }
            grouped[key]['count'] += 1
            grouped[key]['total'] += Decimal(expense.amount)

        category_breakdown = []
        for entry in grouped.values():
            entry_total = entry['total'].quantize(cls.TWO_PLACES)
            pct = (
                round(float((entry_total / total_amount) * Decimal('100')), 1)
                if total_amount > 0
                else 0.0
            )
            category_breakdown.append(
                {
                    'category': entry['category'],
                    'count': entry['count'],
                    'total': entry_total,
                    'percentage': pct,
                }
            )
        category_breakdown.sort(key=lambda item: (-item['total'], item['category'].lower()))

        matching_budget_statuses = FinanceService.review_financial_status(
            user,
            start_date=start_date,
            end_date=end_date,
            category=clean_category or None,
        )

        return {
            'expenses': expenses,
            'total_amount': total_amount,
            'expense_count': expense_count,
            'average_expense': average_expense,
            'category_breakdown': category_breakdown,
            'matching_budget_statuses': matching_budget_statuses,
        }
