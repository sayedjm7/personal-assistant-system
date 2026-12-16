from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .forms import (
    AppointmentForm,
    BudgetForm,
    CustomPasswordChangeForm,
    EmailLoginForm,
    EventForm,
    ExpenseForm,
    FinancialStatusFilterForm,
    FinancialSummaryFilterForm,
    GoalForm,
    GoalProgressForm,
    GoalSummaryFilterForm,
    ProfileUpdateForm,
    RegistrationForm,
    TaskForm,
    TaskStatusForm,
)
from .models import Appointment, Budget, Event, Expense, Goal, Notification, Profile, Task
from .services import ConflictService, DashboardService, FinanceService, NotificationService


# =============================================================================
# Authentication & Profile Views (FR1 - FR6)
# =============================================================================

@never_cache
def register_view(request):
    """FR1 (UC01): Register a new user with unique email and create Profile."""
    if request.user.is_authenticated:
        return redirect('dashboard')

    if request.method == 'POST':
        form = RegistrationForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, 'Account created successfully. Please log in.')
            return redirect('login')
    else:
        form = RegistrationForm()

    return render(request, 'core/auth/register.html', {'form': form})


@never_cache
def login_view(request):
    """FR2 (UC02): Authenticate user via email and hashed password."""
    if request.user.is_authenticated:
        return redirect('dashboard')

    if request.method == 'POST':
        form = EmailLoginForm(request=request, data=request.POST)
        if form.is_valid():
            user = form.get_user()
            login(request, user)
            messages.success(request, 'Welcome back!')
            next_url = (request.POST.get('next') or request.GET.get('next') or '').strip()
            if next_url and url_has_allowed_host_and_scheme(
                next_url,
                allowed_hosts={request.get_host()},
                require_https=request.is_secure(),
            ):
                return redirect(next_url)
            return redirect('dashboard')
    else:
        form = EmailLoginForm(request=request)

    return render(
        request,
        'core/auth/login.html',
        {'form': form, 'next': request.POST.get('next') or request.GET.get('next', '')},
    )


@never_cache
@require_POST
def logout_view(request):
    """FR3 (UC03): Log out the current user and clear session."""
    logout(request)
    messages.info(request, 'You have been logged out.')
    return redirect('login')


@never_cache
@login_required
def profile_view(request):
    """FR4 & FR5 (UC04, UC05): View and update authenticated user's profile."""
    profile, _ = Profile.objects.get_or_create(user=request.user)

    if request.method == 'POST':
        form = ProfileUpdateForm(request.POST, instance=profile)
        if form.is_valid():
            form.save()
            messages.success(request, 'Your profile has been updated.')
            return redirect('profile')
    else:
        form = ProfileUpdateForm(instance=profile)

    return render(
        request,
        'core/auth/profile.html',
        {'form': form, 'profile': profile},
    )


@never_cache
@login_required
def change_password_view(request):
    """FR6 (UC06): Change password after verifying current password."""
    if request.method == 'POST':
        form = CustomPasswordChangeForm(user=request.user, data=request.POST)
        if form.is_valid():
            user = form.save()
            update_session_auth_hash(request, user)
            messages.success(request, 'Your password has been changed successfully.')
            return redirect('profile')
    else:
        form = CustomPasswordChangeForm(user=request.user)

    return render(request, 'core/auth/change_password.html', {'form': form})


# =============================================================================
# Dashboard & Summaries (FR38 - FR40, BR11)
# =============================================================================

@never_cache
@login_required
def dashboard_view(request):
    """
    FR38 (UC16, BR11): Personal Assistant Dashboard showing upcoming appointments & events
    in the next 7 days, pending tasks (To Do & In Progress), active goals with progress bars,
    current budget status cards, and due in-app notifications.
    """
    profile, _ = Profile.objects.get_or_create(user=request.user)
    dashboard_data = DashboardService.get_dashboard_data(request.user)
    return render(
        request,
        'core/dashboard.html',
        {
            'profile': profile,
            **dashboard_data,
        },
    )


@never_cache
@login_required
def summaries_view(request):
    """Summaries hub linking directly to Goal Progress Summary (FR39) and Financial Activity Summary (FR40)."""
    goal_summary = DashboardService.get_goal_progress_summary(request.user)
    finance_summary = DashboardService.get_financial_activity_summary(request.user)
    return render(
        request,
        'core/summaries.html',
        {
            'goal_summary': goal_summary,
            'finance_summary': finance_summary,
        },
    )


@never_cache
@login_required
def goal_summary_view(request):
    """
    FR39 (UC17): Goal Progress Summary with working filter by minimum progress percentage
    (e.g., >= 50%) and optional status filter.
    """
    has_filters = any(
        request.GET.get(param, '').strip()
        for param in ('min_progress', 'status')
    )
    form = GoalSummaryFilterForm(request.GET if has_filters else None)

    min_progress = None
    status_filter = ''
    if has_filters and form.is_valid():
        min_progress = form.cleaned_data.get('min_progress')
        status_filter = form.cleaned_data.get('status') or ''

    summary = DashboardService.get_goal_progress_summary(
        request.user,
        min_progress=min_progress,
        status=status_filter or None,
    )

    return render(
        request,
        'core/goals/summary.html',
        {
            'form': form,
            'has_filters': has_filters,
            'min_progress': min_progress,
            'status_filter': status_filter,
            **summary,
        },
    )


@never_cache
@login_required
def financial_summary_view(request):
    """
    FR40 (UC18): Financial Activity Summary with working filters by date range
    (start/end date) and expense category, displaying filtered expenses and accurate totals.
    """
    has_filters = any(
        request.GET.get(param, '').strip()
        for param in ('start_date', 'end_date', 'category')
    )
    form = FinancialSummaryFilterForm(request.GET if has_filters else None)

    start_date = None
    end_date = None
    category = ''
    if has_filters and form.is_valid():
        start_date = form.cleaned_data.get('start_date')
        end_date = form.cleaned_data.get('end_date')
        category = form.cleaned_data.get('category') or ''

    summary = DashboardService.get_financial_activity_summary(
        request.user,
        start_date=start_date,
        end_date=end_date,
        category=category or None,
    )

    return render(
        request,
        'core/finance/summary.html',
        {
            'form': form,
            'has_filters': has_filters,
            'start_date': start_date,
            'end_date': end_date,
            'category': category,
            'categories': FinanceService.get_user_categories(request.user),
            **summary,
        },
    )


# =============================================================================
# Appointment Views (FR7 - FR11, BR1, BR2)
# =============================================================================

@never_cache
@login_required
def appointments_list_view(request):
    """FR8: List authenticated user's appointments ordered by date and start time."""
    appointments = Appointment.objects.filter(user=request.user).order_by('start_datetime')
    return render(
        request,
        'core/appointments/list.html',
        {'appointments': appointments},
    )


@never_cache
@login_required
def appointment_create_view(request):
    """FR7 & FR11: Create an appointment with BR2 warning-based conflict confirmation."""
    conflicts = []
    show_conflict_warning = False

    if request.method == 'POST':
        form = AppointmentForm(request.POST)
        if form.is_valid():
            start_dt = form.cleaned_data['start_datetime']
            end_dt = form.cleaned_data['end_datetime']
            conflicts = ConflictService.check_appointment_conflicts(
                user=request.user,
                start_datetime=start_dt,
                end_datetime=end_dt,
            )
            confirm_conflict = request.POST.get('confirm_conflict') == '1'

            if conflicts and not confirm_conflict:
                show_conflict_warning = True
            else:
                form.save(user=request.user)
                if conflicts:
                    messages.warning(
                        request,
                        'Appointment saved despite scheduling conflict.',
                    )
                else:
                    messages.success(request, 'Appointment created successfully.')
                return redirect('appointments_list')
    else:
        form = AppointmentForm()

    return render(
        request,
        'core/appointments/form.html',
        {
            'form': form,
            'is_edit': False,
            'conflicts': conflicts,
            'show_conflict_warning': show_conflict_warning,
        },
    )


@never_cache
@login_required
def appointment_edit_view(request, pk):
    """FR9 & FR11: Edit user's appointment with BR2 conflict check (ignoring self)."""
    appointment = get_object_or_404(Appointment, pk=pk, user=request.user)
    conflicts = []
    show_conflict_warning = False

    if request.method == 'POST':
        form = AppointmentForm(request.POST, instance=appointment)
        if form.is_valid():
            start_dt = form.cleaned_data['start_datetime']
            end_dt = form.cleaned_data['end_datetime']
            conflicts = ConflictService.check_appointment_conflicts(
                user=request.user,
                start_datetime=start_dt,
                end_datetime=end_dt,
                exclude_pk=appointment.pk,
            )
            confirm_conflict = request.POST.get('confirm_conflict') == '1'

            if conflicts and not confirm_conflict:
                show_conflict_warning = True
            else:
                form.save(user=request.user)
                if conflicts:
                    messages.warning(
                        request,
                        'Appointment updated despite scheduling conflict.',
                    )
                else:
                    messages.success(request, 'Appointment updated successfully.')
                return redirect('appointments_list')
    else:
        form = AppointmentForm(instance=appointment)

    return render(
        request,
        'core/appointments/form.html',
        {
            'form': form,
            'appointment': appointment,
            'is_edit': True,
            'conflicts': conflicts,
            'show_conflict_warning': show_conflict_warning,
        },
    )


@never_cache
@login_required
@require_POST
def appointment_delete_view(request, pk):
    """FR10: Delete an appointment owned by the authenticated user."""
    appointment = get_object_or_404(Appointment, pk=pk, user=request.user)
    appointment.delete()
    messages.success(request, 'Appointment deleted successfully.')
    return redirect('appointments_list')


# =============================================================================
# Task Views (FR12 - FR17, BR3, BR10)
# =============================================================================

@never_cache
@login_required
def tasks_list_view(request):
    """FR13: List authenticated user's tasks with quick status update controls."""
    tasks = Task.objects.filter(user=request.user).order_by('due_datetime')
    return render(
        request,
        'core/tasks/list.html',
        {
            'tasks': tasks,
            'status_choices': Task.TaskStatus.choices,
        },
    )


@never_cache
@login_required
def task_create_view(request):
    """FR12 & FR17: Create a task with BR10 warning-based conflict confirmation."""
    conflicts = []
    show_conflict_warning = False

    if request.method == 'POST':
        form = TaskForm(request.POST)
        if form.is_valid():
            due_dt = form.cleaned_data['due_datetime']
            conflicts = ConflictService.check_task_conflicts(
                user=request.user,
                due_datetime=due_dt,
            )
            confirm_conflict = request.POST.get('confirm_conflict') == '1'

            if conflicts and not confirm_conflict:
                show_conflict_warning = True
            else:
                form.save(user=request.user)
                if conflicts:
                    messages.warning(
                        request,
                        'Task saved despite scheduling conflict with an appointment.',
                    )
                else:
                    messages.success(request, 'Task created successfully.')
                return redirect('tasks_list')
    else:
        form = TaskForm()

    return render(
        request,
        'core/tasks/form.html',
        {
            'form': form,
            'is_edit': False,
            'conflicts': conflicts,
            'show_conflict_warning': show_conflict_warning,
        },
    )


@never_cache
@login_required
def task_edit_view(request, pk):
    """FR14 & FR17: Edit user's task with BR10 warning-based conflict confirmation."""
    task = get_object_or_404(Task, pk=pk, user=request.user)
    conflicts = []
    show_conflict_warning = False

    if request.method == 'POST':
        form = TaskForm(request.POST, instance=task)
        if form.is_valid():
            due_dt = form.cleaned_data['due_datetime']
            conflicts = ConflictService.check_task_conflicts(
                user=request.user,
                due_datetime=due_dt,
            )
            confirm_conflict = request.POST.get('confirm_conflict') == '1'

            if conflicts and not confirm_conflict:
                show_conflict_warning = True
            else:
                form.save(user=request.user)
                if conflicts:
                    messages.warning(
                        request,
                        'Task updated despite scheduling conflict with an appointment.',
                    )
                else:
                    messages.success(request, 'Task updated successfully.')
                return redirect('tasks_list')
    else:
        form = TaskForm(instance=task)

    return render(
        request,
        'core/tasks/form.html',
        {
            'form': form,
            'task': task,
            'is_edit': True,
            'conflicts': conflicts,
            'show_conflict_warning': show_conflict_warning,
        },
    )


@never_cache
@login_required
@require_POST
def task_update_status_view(request, pk):
    """FR15 (STD1): Quickly update a task's status between To Do, In Progress, and Done."""
    task = get_object_or_404(Task, pk=pk, user=request.user)
    form = TaskStatusForm(request.POST)
    if form.is_valid():
        new_status = form.cleaned_data['status']
        task.update_status(new_status)
        messages.success(request, f'Task status updated to "{new_status}".')
    else:
        messages.error(request, 'Invalid task status selected.')
    return redirect('tasks_list')


@never_cache
@login_required
@require_POST
def task_delete_view(request, pk):
    """FR16: Delete a task owned by the authenticated user."""
    task = get_object_or_404(Task, pk=pk, user=request.user)
    task.delete()
    messages.success(request, 'Task deleted successfully.')
    return redirect('tasks_list')


# =============================================================================
# Goal Views (FR18 - FR22, BR4, STD2)
# =============================================================================

@never_cache
@login_required
def goals_list_view(request):
    """FR19: List authenticated user's goals with progress controls and status."""
    goals = Goal.objects.filter(user=request.user)
    return render(
        request,
        'core/goals/list.html',
        {'goals': goals},
    )


@never_cache
@login_required
def goal_create_view(request):
    """FR18 (BR4): Create a new goal starting at 0% progress and Active status."""
    if request.method == 'POST':
        form = GoalForm(request.POST)
        if form.is_valid():
            form.save(user=request.user)
            messages.success(request, 'Goal created at 0% progress (Active).')
            return redirect('goals_list')
    else:
        form = GoalForm()

    return render(
        request,
        'core/goals/form.html',
        {'form': form, 'is_edit': False},
    )


@never_cache
@login_required
def goal_edit_view(request, pk):
    """FR20 & FR21 (BR4, STD2): Edit goal title and progress with automatic status updates."""
    goal = get_object_or_404(Goal, pk=pk, user=request.user)

    if request.method == 'POST':
        form = GoalForm(request.POST, instance=goal)
        if form.is_valid():
            updated_goal = form.save(user=request.user)
            messages.success(
                request,
                f'Goal updated ({updated_goal.progress:.0f}% — {updated_goal.status}).',
            )
            return redirect('goals_list')
    else:
        form = GoalForm(instance=goal)

    return render(
        request,
        'core/goals/form.html',
        {'form': form, 'goal': goal, 'is_edit': True},
    )


@never_cache
@login_required
@require_POST
def goal_update_progress_view(request, pk):
    """FR21 (BR4, STD2): Update a goal's progress (0-100%) and auto-transition status."""
    goal = get_object_or_404(Goal, pk=pk, user=request.user)
    form = GoalProgressForm(request.POST)
    if form.is_valid():
        goal.update_progress(form.cleaned_data['progress'])
        messages.success(
            request,
            f'Progress for "{goal.title}" updated to {goal.progress:.0f}% ({goal.status}).',
        )
    else:
        error_msg = next(iter(form.errors.get('progress', ['Invalid progress value.'])))
        messages.error(request, error_msg)
    return redirect('goals_list')


@never_cache
@login_required
@require_POST
def goal_delete_view(request, pk):
    """FR22: Delete a goal owned by the authenticated user."""
    goal = get_object_or_404(Goal, pk=pk, user=request.user)
    goal.delete()
    messages.success(request, 'Goal deleted successfully.')
    return redirect('goals_list')


# =============================================================================
# Event & Reminder Views (FR23 - FR27, BR5)
# =============================================================================

def _safe_next_url(request, fallback='dashboard'):
    """Return a safe same-host redirect target from POST 'next', or fallback URL name."""
    next_url = (request.POST.get('next') or '').strip()
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return next_url
    return fallback


@never_cache
@login_required
def events_list_view(request):
    """FR24: List authenticated user's events with their configured reminders."""
    events = (
        Event.objects.filter(user=request.user)
        .prefetch_related('notifications')
        .order_by('event_datetime')
    )
    return render(
        request,
        'core/events/list.html',
        {'events': events, 'now': timezone.now()},
    )


@never_cache
@login_required
def event_create_view(request):
    """FR23 & FR27 (BR5): Create an event with zero or more reminder notifications."""
    if request.method == 'POST':
        form = EventForm(request.POST)
        if form.is_valid():
            event = form.save(user=request.user)
            reminder_times = form.get_requested_reminder_times()
            created_reminders = NotificationService.add_event_reminders(
                user=request.user,
                event=event,
                reminder_times=reminder_times,
            )
            if created_reminders:
                count = len(created_reminders)
                label = 'reminder' if count == 1 else 'reminders'
                messages.success(request, f'Event created with {count} {label}.')
            else:
                messages.success(request, 'Event created successfully.')
            return redirect('events_list')
    else:
        form = EventForm()

    return render(
        request,
        'core/events/form.html',
        {
            'form': form,
            'is_edit': False,
            'existing_reminders': [],
            'custom_reminder_values': form.custom_reminder_values,
            'now': timezone.now(),
        },
    )


@never_cache
@login_required
def event_edit_view(request, pk):
    """FR25 & FR27 (BR5): Edit an event and manage its reminder notifications."""
    event = get_object_or_404(Event, pk=pk, user=request.user)

    if request.method == 'POST':
        form = EventForm(request.POST, instance=event)
        if form.is_valid():
            event = form.save(user=request.user)
            reminder_times = form.get_requested_reminder_times()
            if reminder_times:
                NotificationService.add_event_reminders(
                    user=request.user,
                    event=event,
                    reminder_times=reminder_times,
                )
            messages.success(request, 'Event updated successfully.')
            return redirect('events_list')
    else:
        form = EventForm(instance=event)

    existing_reminders = event.notifications.filter(user=request.user).order_by('notification_time')
    return render(
        request,
        'core/events/form.html',
        {
            'form': form,
            'event': event,
            'is_edit': True,
            'existing_reminders': existing_reminders,
            'custom_reminder_values': form.custom_reminder_values,
            'now': timezone.now(),
        },
    )


@never_cache
@login_required
@require_POST
def event_delete_view(request, pk):
    """FR26: Delete an event owned by the authenticated user (cascades its reminders)."""
    event = get_object_or_404(Event, pk=pk, user=request.user)
    event.delete()
    messages.success(request, 'Event deleted successfully.')
    return redirect('events_list')


@never_cache
@login_required
@require_POST
def event_reminder_delete_view(request, pk, reminder_pk):
    """FR27 (BR5): Remove a reminder notification from an event owned by the user."""
    event = get_object_or_404(Event, pk=pk, user=request.user)
    reminder = get_object_or_404(Notification, pk=reminder_pk, user=request.user, event=event)
    NotificationService.remove_event_reminder(request.user, event, reminder.pk)
    messages.success(request, 'Event reminder removed.')
    next_url = (request.POST.get('next') or '').strip()
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(next_url)
    return redirect('event_edit', pk=event.pk)


# =============================================================================
# In-App Notification Views (FR27, BR5)
# =============================================================================

@never_cache
@login_required
@require_POST
def notification_dismiss_view(request, pk):
    """Mark a due in-app notification owned by the user as read/dismissed."""
    notification = get_object_or_404(Notification, pk=pk, user=request.user)
    NotificationService.dismiss_notification(request.user, notification.pk)
    return redirect(_safe_next_url(request, fallback='dashboard'))


@never_cache
@login_required
@require_POST
def notifications_dismiss_all_view(request):
    """Mark all currently due in-app notifications for the user as read/dismissed."""
    NotificationService.dismiss_all_due_notifications(request.user)
    return redirect(_safe_next_url(request, fallback='dashboard'))


# =============================================================================
# Finance Views: Budgets, Expenses & Financial Status (FR28 - FR37)
# =============================================================================

def _emit_budget_alerts(request, alerts):
    """Display immediate in-app Django warning/danger alert banners for budget alerts (FR37, BR9)."""
    for alert in alerts:
        if alert['level'] == 'error':
            messages.error(request, alert['message'])
        else:
            messages.warning(request, alert['message'])


@never_cache
@login_required
def budgets_list_view(request):
    """FR29 & FR36: List authenticated user's budgets with live spent, remaining, and status."""
    budget_statuses = FinanceService.review_financial_status(request.user)
    return render(
        request,
        'core/finance/budgets_list.html',
        {'budget_statuses': budget_statuses},
    )


@never_cache
@login_required
def budget_create_view(request):
    """FR28 (BR6): Create a budget and evaluate it against existing expenses."""
    if request.method == 'POST':
        form = BudgetForm(request.POST)
        if form.is_valid():
            budget = form.save(user=request.user)
            _, alert = FinanceService.evaluate_budget_change(request.user, budget)
            messages.success(request, 'Budget created successfully.')
            if alert:
                _emit_budget_alerts(request, [alert])
            return redirect('budgets_list')
    else:
        form = BudgetForm()

    return render(
        request,
        'core/finance/budget_form.html',
        {
            'form': form,
            'is_edit': False,
            'categories': FinanceService.get_user_categories(request.user),
        },
    )


@never_cache
@login_required
def budget_edit_view(request, pk):
    """FR30 (BR6): Edit a budget owned by the user and recalculate its status."""
    budget = get_object_or_404(Budget, pk=pk, user=request.user)

    if request.method == 'POST':
        form = BudgetForm(request.POST, instance=budget)
        if form.is_valid():
            updated_budget = form.save(user=request.user)
            _, alert = FinanceService.evaluate_budget_change(request.user, updated_budget)
            messages.success(request, 'Budget updated successfully.')
            if alert:
                _emit_budget_alerts(request, [alert])
            return redirect('budgets_list')
    else:
        form = BudgetForm(instance=budget)

    return render(
        request,
        'core/finance/budget_form.html',
        {
            'form': form,
            'budget': budget,
            'is_edit': True,
            'categories': FinanceService.get_user_categories(request.user),
        },
    )


@never_cache
@login_required
@require_POST
def budget_delete_view(request, pk):
    """FR31: Delete a budget owned by the authenticated user."""
    budget = get_object_or_404(Budget, pk=pk, user=request.user)
    budget.delete()
    messages.success(request, 'Budget deleted successfully.')
    return redirect('budgets_list')


@never_cache
@login_required
def expenses_list_view(request):
    """FR33: List authenticated user's expenses."""
    expenses = Expense.objects.filter(user=request.user).order_by('-date', '-created_at')
    total_expenses = sum((Decimal(e.amount) for e in expenses), Decimal('0.00'))
    return render(
        request,
        'core/finance/expenses_list.html',
        {
            'expenses': expenses,
            'total_expenses': total_expenses,
        },
    )


@never_cache
@login_required
def expense_create_view(request):
    """FR32, FR36, FR37 (BR7, BR9): Create an expense and trigger budget recalculation & alerts."""
    if request.method == 'POST':
        form = ExpenseForm(request.POST)
        if form.is_valid():
            expense = form.save(user=request.user)
            alerts = FinanceService.evaluate_expense_change(
                request.user,
                [(expense.date, expense.category)],
            )
            messages.success(request, 'Expense recorded successfully.')
            _emit_budget_alerts(request, alerts)
            return redirect('expenses_list')
    else:
        form = ExpenseForm()

    return render(
        request,
        'core/finance/expense_form.html',
        {
            'form': form,
            'is_edit': False,
            'categories': FinanceService.get_user_categories(request.user),
        },
    )


@never_cache
@login_required
def expense_edit_view(request, pk):
    """FR34, FR36, FR37 (BR7, BR9): Edit an expense and recalculate affected budgets & alerts."""
    expense = get_object_or_404(Expense, pk=pk, user=request.user)

    if request.method == 'POST':
        old_pair = (expense.date, expense.category)
        form = ExpenseForm(request.POST, instance=expense)
        if form.is_valid():
            updated_expense = form.save(user=request.user)
            new_pair = (updated_expense.date, updated_expense.category)
            alerts = FinanceService.evaluate_expense_change(
                request.user,
                [old_pair, new_pair],
            )
            messages.success(request, 'Expense updated successfully.')
            _emit_budget_alerts(request, alerts)
            return redirect('expenses_list')
    else:
        form = ExpenseForm(instance=expense)

    return render(
        request,
        'core/finance/expense_form.html',
        {
            'form': form,
            'expense': expense,
            'is_edit': True,
            'categories': FinanceService.get_user_categories(request.user),
        },
    )


@never_cache
@login_required
@require_POST
def expense_delete_view(request, pk):
    """FR35, FR36, FR37 (BR9): Delete an expense and recalculate affected budgets & alerts."""
    expense = get_object_or_404(Expense, pk=pk, user=request.user)
    old_pair = (expense.date, expense.category)
    expense.delete()
    alerts = FinanceService.evaluate_expense_change(request.user, [old_pair])
    messages.success(request, 'Expense deleted successfully.')
    _emit_budget_alerts(request, alerts)
    return redirect('expenses_list')


@never_cache
@login_required
def financial_status_view(request):
    """
    UC15 (FR36, FR37, BR8): Review Financial Status view displaying total spent,
    remaining budget (including negative values when exceeded), and status
    for any selected budget, period, or category.
    """
    has_filters = any(
        request.GET.get(param, '').strip()
        for param in ('budget', 'start_date', 'end_date', 'category')
    )
    form = FinancialStatusFilterForm(request.GET if has_filters else None, user=request.user)

    selected_budget = None
    start_date = None
    end_date = None
    category = ''

    if has_filters and form.is_valid():
        selected_budget = form.cleaned_data.get('budget')
        start_date = form.cleaned_data.get('start_date')
        end_date = form.cleaned_data.get('end_date')
        category = form.cleaned_data.get('category') or ''

    budget_statuses = FinanceService.review_financial_status(
        request.user,
        budget=selected_budget,
        start_date=start_date,
        end_date=end_date,
        category=category or None,
    )

    # Also compute matching expenses for the selected filter criteria
    if selected_budget is not None:
        filtered_expenses = list(FinanceService.get_matching_expenses(request.user, selected_budget))
    else:
        exp_qs = Expense.objects.filter(user=request.user).order_by('-date', '-created_at')
        if start_date is not None:
            exp_qs = exp_qs.filter(date__gte=start_date)
        if end_date is not None:
            exp_qs = exp_qs.filter(date__lte=end_date)
        if category:
            exp_qs = exp_qs.filter(category__iexact=category)
        filtered_expenses = list(exp_qs)

    filtered_expenses_total = sum((Decimal(e.amount) for e in filtered_expenses), Decimal('0.00'))
    total_budgeted = sum((Decimal(item['budget'].amount) for item in budget_statuses), Decimal('0.00'))
    total_spent_across_budgets = sum((item['spent'] for item in budget_statuses), Decimal('0.00'))
    total_remaining_across_budgets = total_budgeted - total_spent_across_budgets

    return render(
        request,
        'core/finance/status.html',
        {
            'form': form,
            'has_filters': has_filters,
            'selected_budget': selected_budget,
            'budget_statuses': budget_statuses,
            'filtered_expenses': filtered_expenses,
            'filtered_expenses_total': filtered_expenses_total,
            'total_budgeted': total_budgeted,
            'total_spent_across_budgets': total_spent_across_budgets,
            'total_remaining_across_budgets': total_remaining_across_budgets,
            'categories': FinanceService.get_user_categories(request.user),
        },
    )
