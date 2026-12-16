from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Appointment, Budget, Event, Expense, Goal, Notification, Profile, Task, User
from .services import FinanceService, NotificationService


class BaseAcceptanceTestCase(TestCase):
    """Shared helper utilities for Personal Assistant acceptance tests."""

    DEFAULT_PASSWORD = 'StrongPassword123!'

    def create_user(self, email='student@example.com', password=None, full_name='Test Student', phone='01000000000'):
        raw_password = password or self.DEFAULT_PASSWORD
        user = User.objects.create_user(email=email, password=raw_password)
        Profile.objects.create(user=user, full_name=full_name, phone=phone)
        return user

    def make_aware_dt(self, target_date, hour, minute=0):
        naive = datetime.combine(target_date, time(hour=hour, minute=minute))
        return timezone.make_aware(naive, timezone.get_current_timezone())


class AuthenticationAcceptanceTests(BaseAcceptanceTestCase):
    """Acceptance Tests for Authentication & Password Management (AT01, AT02, AT06)."""

    def test_at01_register_reject_duplicate_email_and_hash_password(self):
        """
        AT01 (FR1 / C1 / NFR2):
        - Valid registration creates User + Profile and redirects to login.
        - Password is stored hashed (never plaintext) and verifies correctly.
        - Duplicate email registration (case-insensitive) is rejected.
        """
        register_url = reverse('register')
        payload = {
            'full_name': 'Nadia Hassan',
            'email': 'Nadia@Example.com',
            'phone': '01012345678',
            'password1': self.DEFAULT_PASSWORD,
            'password2': self.DEFAULT_PASSWORD,
        }

        response = self.client.post(register_url, payload)
        self.assertRedirects(response, reverse('login'))

        user = User.objects.get(email='nadia@example.com')
        self.assertEqual(user.profile.full_name, 'Nadia Hassan')
        self.assertEqual(user.profile.phone, '01012345678')

        # Password must be hashed, not stored as plaintext
        self.assertNotEqual(user.password, self.DEFAULT_PASSWORD)
        self.assertTrue(user.check_password(self.DEFAULT_PASSWORD))

        # Attempt duplicate registration with same email in different case
        dup_payload = {
            'full_name': 'Another Nadia',
            'email': 'NADIA@example.com',
            'phone': '',
            'password1': 'AnotherStrongPass123!',
            'password2': 'AnotherStrongPass123!',
        }
        dup_response = self.client.post(register_url, dup_payload)
        self.assertEqual(dup_response.status_code, 200)
        self.assertFormError(
            dup_response.context['form'],
            'email',
            'An account with this email address already exists.',
        )
        self.assertEqual(User.objects.filter(email__iexact='nadia@example.com').count(), 1)

    def test_at02_login_with_email_and_generic_error_on_invalid_credentials(self):
        """
        AT02 (FR2 / FR3 / C1 / NFR2):
        - Invalid credentials return generic error message and do not authenticate.
        - Valid email and password authenticate and redirect to dashboard.
        - Protected views include no-cache headers and redirect after logout.
        """
        self.create_user(email='ali@example.com', password=self.DEFAULT_PASSWORD)
        login_url = reverse('login')

        # Invalid password -> generic error message
        bad_response = self.client.post(
            login_url,
            {'email': 'ali@example.com', 'password': 'WrongPassword999!'},
        )
        self.assertEqual(bad_response.status_code, 200)
        self.assertContains(bad_response, 'Invalid email or password.')
        self.assertNotIn('_auth_user_id', self.client.session)

        # Valid login -> redirects to dashboard
        good_response = self.client.post(
            login_url,
            {'email': 'ali@example.com', 'password': self.DEFAULT_PASSWORD},
        )
        self.assertRedirects(good_response, reverse('dashboard'))
        self.assertIn('_auth_user_id', self.client.session)

        # Verify @never_cache on dashboard and logout clears session
        dash_response = self.client.get(reverse('dashboard'))
        self.assertEqual(dash_response.status_code, 200)
        self.assertIn('no-cache', dash_response.headers.get('Cache-Control', '').lower())

        logout_response = self.client.post(reverse('logout'))
        self.assertRedirects(logout_response, login_url)
        after_logout = self.client.get(reverse('dashboard'))
        self.assertRedirects(after_logout, f"{login_url}?next={reverse('dashboard')}")

    def test_at06_change_password_requires_current_password_and_updates_hash(self):
        """
        AT06 (FR6):
        - Changing password with an incorrect current password fails.
        - Changing password with valid current password updates the hash, keeps
          the user authenticated, and allows re-login only with the new password.
        """
        user = self.create_user(email='sara@example.com', password=self.DEFAULT_PASSWORD)
        self.client.force_login(user)
        change_url = reverse('change_password')
        new_password = 'NewSecurePassword456!'

        # Wrong current password -> rejected
        wrong_old = self.client.post(
            change_url,
            {
                'old_password': 'IncorrectOldPassword!',
                'new_password1': new_password,
                'new_password2': new_password,
            },
        )
        self.assertEqual(wrong_old.status_code, 200)
        self.assertTrue(wrong_old.context['form'].errors.get('old_password'))
        user.refresh_from_db()
        self.assertTrue(user.check_password(self.DEFAULT_PASSWORD))

        # Correct current password -> succeeds and redirects to profile
        ok_response = self.client.post(
            change_url,
            {
                'old_password': self.DEFAULT_PASSWORD,
                'new_password1': new_password,
                'new_password2': new_password,
            },
        )
        self.assertRedirects(ok_response, reverse('profile'))

        user.refresh_from_db()
        self.assertNotEqual(user.password, new_password)
        self.assertTrue(user.check_password(new_password))
        self.assertFalse(user.check_password(self.DEFAULT_PASSWORD))

        # Logout and verify old password fails while new password succeeds
        self.client.post(reverse('logout'))
        old_login = self.client.post(
            reverse('login'),
            {'email': 'sara@example.com', 'password': self.DEFAULT_PASSWORD},
        )
        self.assertEqual(old_login.status_code, 200)
        self.assertNotIn('_auth_user_id', self.client.session)

        new_login = self.client.post(
            reverse('login'),
            {'email': 'sara@example.com', 'password': new_password},
        )
        self.assertRedirects(new_login, reverse('dashboard'))


class SchedulingConflictAcceptanceTests(BaseAcceptanceTestCase):
    """Acceptance Tests for Appointments & Tasks (AT11, AT15, AT17)."""

    def setUp(self):
        self.user = self.create_user(email='planner@example.com')
        self.client.force_login(self.user)
        self.target_date = timezone.localdate() + timedelta(days=2)

    def test_at11_appointment_overlap_warning_and_save_anyway(self):
        """
        AT11 (FR7 / FR11 / BR2):
        - Creating an appointment overlapping an existing one displays a warning
          listing the conflicting appointment and does not save until confirmed.
        - Confirming with "Save Anyway" (confirm_conflict=1) saves the appointment.
        - Editing an existing appointment does not conflict with itself.
        """
        existing = Appointment.objects.create(
            user=self.user,
            title='Dentist Appointment',
            start_datetime=self.make_aware_dt(self.target_date, 10, 0),
            end_datetime=self.make_aware_dt(self.target_date, 11, 0),
        )

        create_url = reverse('appointment_create')
        overlap_payload = {
            'title': 'Team Sync',
            'date': self.target_date.strftime('%Y-%m-%d'),
            'start_time': '10:30',
            'end_time': '11:30',
        }

        # Step 1: First submission triggers conflict warning without saving
        warn_response = self.client.post(create_url, overlap_payload)
        self.assertEqual(warn_response.status_code, 200)
        self.assertTrue(warn_response.context['show_conflict_warning'])
        self.assertIn(existing, warn_response.context['conflicts'])
        self.assertContains(warn_response, 'Dentist Appointment')
        self.assertEqual(Appointment.objects.filter(user=self.user).count(), 1)

        # Step 2: Confirm "Save Anyway" saves the overlapping appointment
        confirm_payload = {**overlap_payload, 'confirm_conflict': '1'}
        save_response = self.client.post(create_url, confirm_payload)
        self.assertRedirects(save_response, reverse('appointments_list'))
        self.assertEqual(Appointment.objects.filter(user=self.user).count(), 2)
        self.assertTrue(Appointment.objects.filter(user=self.user, title='Team Sync').exists())

        # Step 3: Editing an appointment to a non-overlapping slot with itself succeeds cleanly
        solo_date = self.target_date + timedelta(days=1)
        solo_appt = Appointment.objects.create(
            user=self.user,
            title='Solo Review',
            start_datetime=self.make_aware_dt(solo_date, 13, 0),
            end_datetime=self.make_aware_dt(solo_date, 14, 0),
        )
        edit_response = self.client.post(
            reverse('appointment_edit', args=[solo_appt.pk]),
            {
                'title': 'Solo Review Updated',
                'date': solo_date.strftime('%Y-%m-%d'),
                'start_time': '13:15',
                'end_time': '14:15',
            },
        )
        self.assertRedirects(edit_response, reverse('appointments_list'))
        solo_appt.refresh_from_db()
        self.assertEqual(solo_appt.title, 'Solo Review Updated')

    def test_at15_task_status_updates(self):
        """
        AT15 (FR12 / FR15 / BR3 / STD1):
        - New task defaults to 'To Do'.
        - Status can be updated across 'To Do' -> 'In Progress' -> 'Done'.
        - Invalid status values are rejected without changing the task.
        """
        task = Task.objects.create(
            user=self.user,
            title='Finish SE Report',
            due_datetime=self.make_aware_dt(self.target_date, 16, 0),
            priority=Task.Priority.HIGH,
        )
        self.assertEqual(task.status, Task.TaskStatus.TO_DO)

        status_url = reverse('task_update_status', args=[task.pk])

        # To Do -> In Progress
        resp1 = self.client.post(status_url, {'status': Task.TaskStatus.IN_PROGRESS})
        self.assertRedirects(resp1, reverse('tasks_list'))
        task.refresh_from_db()
        self.assertEqual(task.status, Task.TaskStatus.IN_PROGRESS)

        # In Progress -> Done
        resp2 = self.client.post(status_url, {'status': Task.TaskStatus.DONE})
        self.assertRedirects(resp2, reverse('tasks_list'))
        task.refresh_from_db()
        self.assertEqual(task.status, Task.TaskStatus.DONE)

        # Invalid status -> rejected, status remains Done
        resp_invalid = self.client.post(status_url, {'status': 'Cancelled'})
        self.assertRedirects(resp_invalid, reverse('tasks_list'))
        task.refresh_from_db()
        self.assertEqual(task.status, Task.TaskStatus.DONE)

    def test_at17_task_conflict_warning_with_appointment_and_save_anyway(self):
        """
        AT17 (FR17 / BR10):
        - Creating a task whose due_datetime falls within an existing appointment
          [start_datetime, end_datetime] displays a conflict warning without saving.
        - Confirming "Save Anyway" (confirm_conflict=1) saves the task.
        """
        appt = Appointment.objects.create(
            user=self.user,
            title='Software Engineering Lecture',
            start_datetime=self.make_aware_dt(self.target_date, 14, 0),
            end_datetime=self.make_aware_dt(self.target_date, 15, 30),
        )

        create_url = reverse('task_create')
        due_str = f'{self.target_date.strftime("%Y-%m-%d")}T14:45'
        task_payload = {
            'title': 'Submit Lab Quiz',
            'due_datetime': due_str,
            'priority': Task.Priority.HIGH,
            'status': Task.TaskStatus.TO_DO,
        }

        # First POST -> conflict warning shown, task not yet saved
        warn_response = self.client.post(create_url, task_payload)
        self.assertEqual(warn_response.status_code, 200)
        self.assertTrue(warn_response.context['show_conflict_warning'])
        self.assertIn(appt, warn_response.context['conflicts'])
        self.assertContains(warn_response, 'Software Engineering Lecture')
        self.assertEqual(Task.objects.filter(user=self.user).count(), 0)

        # Second POST with confirm_conflict=1 -> task saved
        confirm_response = self.client.post(
            create_url,
            {**task_payload, 'confirm_conflict': '1'},
        )
        self.assertRedirects(confirm_response, reverse('tasks_list'))
        self.assertEqual(Task.objects.filter(user=self.user, title='Submit Lab Quiz').count(), 1)


class GoalAndEventAcceptanceTests(BaseAcceptanceTestCase):
    """Acceptance Tests for Goals & Event Notifications (AT18, AT20, AT27)."""

    def setUp(self):
        self.user = self.create_user(email='achiever@example.com')
        self.client.force_login(self.user)

    def test_at18_and_at20_goal_initial_state_progress_update_and_auto_completed(self):
        """
        AT18 & AT20 (FR18 / FR20 / FR21 / BR4 / STD2):
        - Creating a goal with title only initializes progress at 0% and status Active.
        - Updating progress to 50% keeps status Active.
        - Updating progress to 100% automatically transitions status to Completed.
        - Lowering progress below 100% transitions status back to Active.
        - Out-of-range progress (>100 or <0) is rejected.
        """
        # AT18: Create goal with title only
        create_resp = self.client.post(
            reverse('goal_create'),
            {'title': 'Complete Django Course'},
        )
        self.assertRedirects(create_resp, reverse('goals_list'))

        goal = Goal.objects.get(user=self.user, title='Complete Django Course')
        self.assertEqual(goal.progress, 0.0)
        self.assertEqual(goal.status, Goal.GoalStatus.ACTIVE)

        progress_url = reverse('goal_update_progress', args=[goal.pk])

        # AT20: Update progress to 50% -> still Active
        resp_50 = self.client.post(progress_url, {'progress': '50'})
        self.assertRedirects(resp_50, reverse('goals_list'))
        goal.refresh_from_db()
        self.assertEqual(goal.progress, 50.0)
        self.assertEqual(goal.status, Goal.GoalStatus.ACTIVE)

        # AT20: Update progress to 100% -> automatically Completed
        resp_100 = self.client.post(progress_url, {'progress': '100'})
        self.assertRedirects(resp_100, reverse('goals_list'))
        goal.refresh_from_db()
        self.assertEqual(goal.progress, 100.0)
        self.assertEqual(goal.status, Goal.GoalStatus.COMPLETED)

        # Lowering progress below 100% -> reverts to Active (STD2)
        resp_75 = self.client.post(progress_url, {'progress': '75'})
        self.assertRedirects(resp_75, reverse('goals_list'))
        goal.refresh_from_db()
        self.assertEqual(goal.progress, 75.0)
        self.assertEqual(goal.status, Goal.GoalStatus.ACTIVE)

        # Out-of-range progress (>100) -> rejected, value unchanged
        resp_invalid = self.client.post(progress_url, {'progress': '150'})
        self.assertRedirects(resp_invalid, reverse('goals_list'))
        goal.refresh_from_db()
        self.assertEqual(goal.progress, 75.0)

    def test_at27_multiple_event_notifications_triggered_when_time_reached(self):
        """
        AT27 (FR23 / FR27 / BR5):
        - Creating an event supports multiple reminder notifications (presets + custom).
        - Reminders whose notification_time is in the future are NOT yet due.
        - Once their notification_time is reached (now >= notification_time),
          all reached reminders are returned by NotificationService and displayed
          as active in-app notifications when the user visits a page.
        """
        now = timezone.now()
        event_dt = now + timedelta(days=2)
        custom_dt = event_dt - timedelta(hours=3)

        event_local = timezone.localtime(event_dt)
        custom_local = timezone.localtime(custom_dt)

        create_resp = self.client.post(
            reverse('event_create'),
            {
                'title': 'Final Project Defense',
                'event_datetime': event_local.strftime('%Y-%m-%dT%H:%M'),
                'reminder_1_day': 'on',
                'reminder_1_hour': 'on',
                'custom_reminders': [custom_local.strftime('%Y-%m-%dT%H:%M')],
            },
        )
        self.assertRedirects(create_resp, reverse('events_list'))

        event = Event.objects.get(user=self.user, title='Final Project Defense')
        reminders = list(Notification.objects.filter(user=self.user, event=event).order_by('notification_time'))
        self.assertEqual(len(reminders), 3)

        # Before any reminder time is reached -> 0 due notifications
        due_now = list(NotificationService.get_due_notifications(self.user, now=now))
        self.assertEqual(len(due_now), 0)

        # After 1-day and 3-hour reminders are reached, but before 1-hour reminder
        mid_check_time = event_dt - timedelta(hours=2)
        due_mid = list(NotificationService.get_due_notifications(self.user, now=mid_check_time))
        self.assertEqual(len(due_mid), 2)

        # After all 3 reminder times are reached
        all_reached_time = event_dt - timedelta(minutes=30)
        due_all = list(NotificationService.get_due_notifications(self.user, now=all_reached_time))
        self.assertEqual(len(due_all), 3)

        # Simulate two reminders already due at current real time and verify in-app rendering
        reminders[0].notification_time = now - timedelta(minutes=10)
        reminders[0].save(update_fields=['notification_time'])
        reminders[1].notification_time = now - timedelta(minutes=5)
        reminders[1].save(update_fields=['notification_time'])

        dash_resp = self.client.get(reverse('dashboard'))
        self.assertEqual(dash_resp.status_code, 200)
        self.assertEqual(dash_resp.context['active_notifications_count'], 2)
        self.assertContains(dash_resp, 'Final Project Defense')


class FinanceAcceptanceTests(BaseAcceptanceTestCase):
    """Acceptance Tests for Budgets, Expenses & Alerts (AT36, AT37)."""

    def setUp(self):
        self.user = self.create_user(email='finance@example.com')
        self.client.force_login(self.user)
        today = timezone.localdate()
        self.period_start = today - timedelta(days=5)
        self.period_end = today + timedelta(days=25)
        self.expense_date = today

    def test_at36_and_at37_expense_totals_remaining_threshold_and_exceeded_alerts(self):
        """
        AT36 & AT37 (FR28 / FR32 / FR36 / FR37 / BR6 - BR9 / STD3):
        - Calculates accurate total spent and remaining budget for matching expenses.
        - Triggers Threshold Reached alert when spent >= threshold% (and <= budget).
        - Triggers Budget Exceeded alert with negative remaining budget when spent > budget.
        """
        budget = Budget.objects.create(
            user=self.user,
            amount=Decimal('1000.00'),
            start_date=self.period_start,
            end_date=self.period_end,
            category='Food',
            threshold=80.0,
        )

        expense_create_url = reverse('expense_create')

        # Unrelated category expense should NOT affect the Food budget
        self.client.post(
            expense_create_url,
            {
                'amount': '300.00',
                'date': self.expense_date.strftime('%Y-%m-%d'),
                'category': 'Transport',
                'description': 'Monthly bus pass',
            },
        )

        # AT36: Add 500.00 Food expense -> Normal status, remaining = 500.00
        resp1 = self.client.post(
            expense_create_url,
            {
                'amount': '500.00',
                'date': self.expense_date.strftime('%Y-%m-%d'),
                'category': 'Food',
                'description': 'Groceries week 1',
            },
        )
        self.assertRedirects(resp1, reverse('expenses_list'))

        status1 = FinanceService.calculate_budget_status(budget)
        self.assertEqual(status1['spent'], Decimal('500.00'))
        self.assertEqual(status1['remaining'], Decimal('500.00'))
        self.assertEqual(status1['status'], Budget.BudgetStatus.NORMAL.value)
        self.assertFalse(
            Notification.objects.filter(user=self.user, budget=budget, is_read=False).exists()
        )

        # AT37 (Threshold Reached): Add 350.00 Food expense -> spent = 850.00 (85% >= 80%)
        resp2 = self.client.post(
            expense_create_url,
            {
                'amount': '350.00',
                'date': self.expense_date.strftime('%Y-%m-%d'),
                'category': 'Food',
                'description': 'Groceries week 2',
            },
        )
        self.assertRedirects(resp2, reverse('expenses_list'))

        status2 = FinanceService.calculate_budget_status(budget)
        self.assertEqual(status2['spent'], Decimal('850.00'))
        self.assertEqual(status2['remaining'], Decimal('150.00'))
        self.assertEqual(status2['status'], Budget.BudgetStatus.THRESHOLD_REACHED.value)

        threshold_notif = Notification.objects.filter(
            user=self.user, budget=budget, is_read=False
        ).first()
        self.assertIsNotNone(threshold_notif)
        self.assertIn('Budget Threshold Reached', threshold_notif.message)

        msgs2 = [str(m) for m in get_messages(resp2.wsgi_request)]
        self.assertTrue(any('Budget Threshold Reached' in m for m in msgs2))

        # AT37 (Budget Exceeded): Add 250.00 Food expense -> spent = 1100.00, remaining = -100.00
        resp3 = self.client.post(
            expense_create_url,
            {
                'amount': '250.00',
                'date': self.expense_date.strftime('%Y-%m-%d'),
                'category': 'Food',
                'description': 'Dinner with friends',
            },
        )
        self.assertRedirects(resp3, reverse('expenses_list'))

        status3 = FinanceService.calculate_budget_status(budget)
        self.assertEqual(status3['spent'], Decimal('1100.00'))
        self.assertEqual(status3['remaining'], Decimal('-100.00'))
        self.assertEqual(status3['status'], Budget.BudgetStatus.BUDGET_EXCEEDED.value)

        exceeded_notif = Notification.objects.filter(
            user=self.user, budget=budget, is_read=False
        ).first()
        self.assertIsNotNone(exceeded_notif)
        self.assertIn('Budget Exceeded', exceeded_notif.message)
        self.assertIn('-100.00', exceeded_notif.message)

        msgs3 = [str(m) for m in get_messages(resp3.wsgi_request)]
        self.assertTrue(any('Budget Exceeded' in m for m in msgs3))

        # Verify Review Financial Status page displays negative remaining and Exceeded status
        status_page = self.client.get(reverse('financial_status'), {'budget': budget.pk})
        self.assertEqual(status_page.status_code, 200)
        self.assertContains(status_page, 'Budget Exceeded')
        self.assertContains(status_page, '-100.00')


class DashboardAndSummaryAcceptanceTests(BaseAcceptanceTestCase):
    """Acceptance Tests for Dashboard & Filtered Summaries (AT38, AT39, AT40)."""

    def setUp(self):
        self.user = self.create_user(email='overview@example.com')
        self.other_user = self.create_user(email='other@example.com', full_name='Other User')
        self.client.force_login(self.user)

    def test_at38_dashboard_seven_day_filter_and_pending_tasks_only(self):
        """
        AT38 (FR38 / BR11 / C1):
        - Dashboard shows only upcoming appointments and events within the next 7 days.
        - Dashboard shows only pending tasks (To Do and In Progress), excluding Done tasks.
        - Dashboard shows only Active goals, excluding Completed goals.
        - Data belonging to other users is strictly excluded.
        """
        now = timezone.now()
        today = timezone.localdate()

        # Appointments: 1 within 7 days, 1 beyond 7 days, 1 in the past, 1 for another user
        appt_soon = Appointment.objects.create(
            user=self.user,
            title='Advisor Meeting',
            start_datetime=now + timedelta(days=2),
            end_datetime=now + timedelta(days=2, hours=1),
        )
        appt_far = Appointment.objects.create(
            user=self.user,
            title='Next Month Conference',
            start_datetime=now + timedelta(days=10),
            end_datetime=now + timedelta(days=10, hours=1),
        )
        appt_past = Appointment.objects.create(
            user=self.user,
            title='Yesterday Standup',
            start_datetime=now - timedelta(days=1, hours=2),
            end_datetime=now - timedelta(days=1, hours=1),
        )
        appt_other = Appointment.objects.create(
            user=self.other_user,
            title='Other User Private Meeting',
            start_datetime=now + timedelta(days=1),
            end_datetime=now + timedelta(days=1, hours=1),
        )

        # Events: 1 within 7 days, 1 beyond 7 days
        event_soon = Event.objects.create(
            user=self.user,
            title='Hackathon Kickoff',
            event_datetime=now + timedelta(days=3),
        )
        event_far = Event.objects.create(
            user=self.user,
            title='Summer Graduation',
            event_datetime=now + timedelta(days=14),
        )

        # Tasks: To Do, In Progress, Done, and another user's pending task
        task_todo = Task.objects.create(
            user=self.user,
            title='Write Unit Tests',
            due_datetime=now + timedelta(days=1),
            priority=Task.Priority.HIGH,
            status=Task.TaskStatus.TO_DO,
        )
        task_in_progress = Task.objects.create(
            user=self.user,
            title='Polish CSS Styles',
            due_datetime=now + timedelta(days=2),
            priority=Task.Priority.MEDIUM,
            status=Task.TaskStatus.IN_PROGRESS,
        )
        task_done = Task.objects.create(
            user=self.user,
            title='Setup Django Project',
            due_datetime=now + timedelta(days=1),
            priority=Task.Priority.LOW,
            status=Task.TaskStatus.DONE,
        )
        task_other = Task.objects.create(
            user=self.other_user,
            title='Other User Secret Task',
            due_datetime=now + timedelta(days=1),
            priority=Task.Priority.HIGH,
            status=Task.TaskStatus.TO_DO,
        )

        # Goals: 1 Active, 1 Completed
        goal_active = Goal.objects.create(
            user=self.user,
            title='Read 10 Books',
            progress=40.0,
            status=Goal.GoalStatus.ACTIVE,
        )
        goal_completed = Goal.objects.create(
            user=self.user,
            title='Finish Phase 2',
            progress=100.0,
            status=Goal.GoalStatus.COMPLETED,
        )

        # Current budget active today
        Budget.objects.create(
            user=self.user,
            amount=Decimal('500.00'),
            start_date=today - timedelta(days=2),
            end_date=today + timedelta(days=10),
            category='Food',
            threshold=80.0,
        )

        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)

        # 7-day appointment filter
        self.assertEqual(response.context['upcoming_appointments'], [appt_soon])
        self.assertNotIn(appt_far, response.context['upcoming_appointments'])
        self.assertNotIn(appt_past, response.context['upcoming_appointments'])
        self.assertNotIn(appt_other, response.context['upcoming_appointments'])

        # 7-day event filter
        self.assertEqual(response.context['upcoming_events'], [event_soon])
        self.assertNotIn(event_far, response.context['upcoming_events'])

        # Pending tasks only (To Do & In Progress, excluding Done and other users)
        pending_tasks = response.context['pending_tasks']
        self.assertEqual(len(pending_tasks), 2)
        self.assertIn(task_todo, pending_tasks)
        self.assertIn(task_in_progress, pending_tasks)
        self.assertNotIn(task_done, pending_tasks)
        self.assertNotIn(task_other, pending_tasks)

        # Active goals only
        self.assertEqual(response.context['active_goals'], [goal_active])
        self.assertNotIn(goal_completed, response.context['active_goals'])

    def test_at39_goal_progress_summary_filter(self):
        """
        AT39 (FR39 / UC17):
        - Filtering Goal Progress Summary by minimum progress (e.g., >= 50%) returns
          only goals meeting the threshold with accurate summary statistics.
        - Combining min_progress and status filters narrows results accurately.
        """
        goal_low = Goal.objects.create(
            user=self.user,
            title='Learn German',
            progress=20.0,
            status=Goal.GoalStatus.ACTIVE,
        )
        goal_mid = Goal.objects.create(
            user=self.user,
            title='Build Portfolio',
            progress=60.0,
            status=Goal.GoalStatus.ACTIVE,
        )
        goal_done = Goal.objects.create(
            user=self.user,
            title='Complete Midterm',
            progress=100.0,
            status=Goal.GoalStatus.COMPLETED,
        )
        # Another user's goal should never appear
        Goal.objects.create(
            user=self.other_user,
            title='Other User Goal',
            progress=90.0,
            status=Goal.GoalStatus.ACTIVE,
        )

        summary_url = reverse('goal_summary')

        # Filter by min_progress=50
        resp = self.client.get(summary_url, {'min_progress': '50'})
        self.assertEqual(resp.status_code, 200)
        goals = resp.context['goals']
        self.assertEqual(len(goals), 2)
        self.assertIn(goal_mid, goals)
        self.assertIn(goal_done, goals)
        self.assertNotIn(goal_low, goals)
        self.assertEqual(resp.context['total_count'], 2)
        self.assertEqual(resp.context['active_count'], 1)
        self.assertEqual(resp.context['completed_count'], 1)
        self.assertEqual(resp.context['average_progress'], 80.0)

        # Filter by min_progress=50 and status=Active
        resp_active = self.client.get(summary_url, {'min_progress': '50', 'status': 'Active'})
        self.assertEqual(resp_active.status_code, 200)
        self.assertEqual(resp_active.context['goals'], [goal_mid])

    def test_at40_financial_activity_summary_date_and_category_filter(self):
        """
        AT40 (FR40 / UC18):
        - Filtering Financial Activity Summary by date range and category returns
          only matching expenses and computes accurate total and average amounts.
        """
        exp_match_1 = Expense.objects.create(
            user=self.user,
            amount=Decimal('100.00'),
            date=date(2026, 3, 2),
            category='Food',
            description='Supermarket',
        )
        exp_match_2 = Expense.objects.create(
            user=self.user,
            amount=Decimal('150.00'),
            date=date(2026, 3, 8),
            category='Food',
            description='Restaurant',
        )
        exp_wrong_cat = Expense.objects.create(
            user=self.user,
            amount=Decimal('80.00'),
            date=date(2026, 3, 5),
            category='Transport',
            description='Uber',
        )
        exp_out_of_range = Expense.objects.create(
            user=self.user,
            amount=Decimal('200.00'),
            date=date(2026, 3, 25),
            category='Food',
            description='Late month groceries',
        )
        # Another user's matching expense must be excluded
        Expense.objects.create(
            user=self.other_user,
            amount=Decimal('999.00'),
            date=date(2026, 3, 5),
            category='Food',
            description='Other user expense',
        )

        response = self.client.get(
            reverse('financial_summary'),
            {
                'start_date': '2026-03-01',
                'end_date': '2026-03-10',
                'category': 'Food',
            },
        )
        self.assertEqual(response.status_code, 200)

        expenses = response.context['expenses']
        self.assertEqual(len(expenses), 2)
        self.assertIn(exp_match_1, expenses)
        self.assertIn(exp_match_2, expenses)
        self.assertNotIn(exp_wrong_cat, expenses)
        self.assertNotIn(exp_out_of_range, expenses)

        self.assertEqual(response.context['expense_count'], 2)
        self.assertEqual(response.context['total_amount'], Decimal('250.00'))
        self.assertEqual(response.context['average_expense'], Decimal('125.00'))
